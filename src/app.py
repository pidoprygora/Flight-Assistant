"""AWS Lambda handler for Flight Assistant Telegram bot."""

import json
import logging
import os
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import date
from typing import Any, Optional

import boto3
from botocore.exceptions import ClientError

from aviation_edge import AviationEdgeError, create_aviation_edge_client
from llm import LLMError, create_llm_client
from ryanair import create_ryanair_client
from wizzair import create_wizzair_client
from models import CallbackAction, CallbackData, SearchParams
from render import (
    render_clarification,
    render_error,
    render_flights_page,
    render_help,
    render_no_results,
    render_searching,
    render_suggestions,
    render_welcome,
)
from storage import DynamoDBStorage, StorageError, create_storage, PAGE_SIZE
from telegram import (
    TelegramClient,
    TelegramError,
    create_pagination_keyboard,
    create_suggestion_keyboard,
    create_telegram_client,
    parse_update,
    validate_webhook_secret,
)

logger = logging.getLogger()
logger.setLevel(os.environ.get("LOG_LEVEL", "INFO"))

ssm_client = boto3.client("ssm")
_secrets_cache: dict[str, str] = {}


def get_secret(param_name: str) -> str:
    """Retrieve secret from SSM Parameter Store with caching."""
    if param_name in _secrets_cache:
        return _secrets_cache[param_name]

    try:
        response = ssm_client.get_parameter(Name=param_name, WithDecryption=True)
        value = response["Parameter"]["Value"]
        _secrets_cache[param_name] = value
        return value
    except Exception as e:
        logger.error(f"Failed to get SSM parameter {param_name}: {e}")
        raise


_processed_updates: set[int] = set()


def _is_duplicate_update(update_id: int) -> bool:
    """Prevent processing the same Telegram update twice (webhook retries)."""
    if update_id in _processed_updates:
        return True

    try:
        cache_table_name = os.environ.get("CACHE_TABLE_NAME", "FlightSearchCache")
        table = boto3.resource("dynamodb").Table(cache_table_name)
        table.put_item(
            Item={
                "search_id": f"upd_{update_id}",
                "ttl": int(time.time()) + 300,
            },
            ConditionExpression="attribute_not_exists(search_id)",
        )
        _processed_updates.add(update_id)
        if len(_processed_updates) > 200:
            _processed_updates.clear()
        return False
    except ClientError as e:
        if e.response["Error"]["Code"] == "ConditionalCheckFailedException":
            return True
        logger.warning(f"Dedup check failed: {e}")
        return False


def lambda_handler(event: dict, context: Any) -> dict:
    """Main Lambda handler for Telegram webhook."""
    logger.info(f"Received event: {json.dumps(event)[:500]}")

    headers = {k.lower(): v for k, v in event.get("headers", {}).items()}

    try:
        webhook_secret = get_secret(os.environ["SSM_PARAM_WEBHOOK_SECRET"])
        if not validate_webhook_secret(headers, webhook_secret):
            logger.warning("Invalid webhook secret")
            return {"statusCode": 401, "body": "Unauthorized"}
    except Exception as e:
        logger.error(f"Failed to validate webhook secret: {e}")
        return {"statusCode": 500, "body": "Internal error"}

    try:
        body = json.loads(event.get("body", "{}"))
    except json.JSONDecodeError:
        logger.error("Invalid JSON in request body")
        return {"statusCode": 400, "body": "Invalid JSON"}

    update_id = body.get("update_id")
    if update_id and _is_duplicate_update(update_id):
        logger.info(f"Skipping duplicate update {update_id}")
        return {"statusCode": 200, "body": "OK"}

    try:
        update = parse_update(body)
        logger.info(
            f"Processing update {update['update_id']}: "
            f"type={update['type']}, chat_id={update['chat_id']}"
        )

        telegram_token = get_secret(os.environ["SSM_PARAM_TELEGRAM_TOKEN"])
        telegram = create_telegram_client(telegram_token)

        if update["type"] == "message":
            handle_message(update, telegram)
        elif update["type"] == "callback_query":
            handle_callback_query(update, telegram)
        else:
            logger.debug(f"Ignoring update type: {update['type']}")

    except Exception as e:
        logger.exception(f"Error processing update: {e}")
        try:
            if update.get("chat_id"):
                telegram.send_message(
                    chat_id=update["chat_id"],
                    text=render_error("Something went wrong. Please try again."),
                )
        except Exception:
            pass

    return {"statusCode": 200, "body": "OK"}


def search_all_providers(
    params: SearchParams,
    amadeus_client_id: str,
    amadeus_client_secret: str,
) -> list:
    """Search flights from Amadeus, Ryanair, and Wizz Air in parallel.

    Amadeus is the primary source — its errors are raised to the caller.
    Ryanair and Wizz Air are secondary sources — their errors are logged but not raised.
    """

    def _search_lcc(name: str, factory, **kwargs) -> list:
        try:
            print(f"[{name}] Starting search {params.origin_code}->{params.destination_code}")
            client = factory()
            results = client.search_flights(**kwargs)
            print(f"[{name}] Found {len(results)} flights")
            return results
        except Exception as e:
            print(f"[{name}] FAILED: {type(e).__name__}: {e}")
            return []

    search_kwargs = dict(
        dep_iata=params.origin_code,
        arr_iata=params.destination_code,
        date_from=params.date_from,
        date_to=params.date_to,
        adults=params.adults,
        currency=params.currency,
    )

    print(f"[SEARCH] Starting parallel search for {params.origin_code}->{params.destination_code}")
    lcc_executor = ThreadPoolExecutor(max_workers=2)
    ryanair_future = lcc_executor.submit(
        _search_lcc, "RYANAIR", create_ryanair_client, **search_kwargs
    )
    wizzair_future = lcc_executor.submit(
        _search_lcc, "WIZZAIR", create_wizzair_client, **search_kwargs
    )

    amadeus_client = create_aviation_edge_client(amadeus_client_id, amadeus_client_secret)
    amadeus_flights = amadeus_client.search_flights(**search_kwargs)
    print(f"[AMADEUS] Found {len(amadeus_flights)} flights")

    ryanair_flights = []
    wizzair_flights = []
    try:
        ryanair_flights = ryanair_future.result(timeout=REQUEST_TIMEOUT)
    except Exception as e:
        print(f"[RYANAIR] Thread FAILED: {type(e).__name__}: {e}")
    try:
        wizzair_flights = wizzair_future.result(timeout=REQUEST_TIMEOUT)
    except Exception as e:
        print(f"[WIZZAIR] Thread FAILED: {type(e).__name__}: {e}")
    finally:
        lcc_executor.shutdown(wait=False)

    all_flights = amadeus_flights + ryanair_flights + wizzair_flights

    seen: set[tuple] = set()
    unique: list = []
    for f in all_flights:
        key = (
            f.airline_code, f.flight_number,
            f.departure_date, f.departure_time,
            f.origin, f.destination,
        )
        if key not in seen:
            seen.add(key)
            unique.append(f)

    if params.airline_filter:
        code = params.airline_filter.upper()
        before = len(unique)
        unique = [
            f for f in unique
            if f.airline_code.upper() == code
        ]
        print(f"[FILTER] airline_code={code}: {before} -> {len(unique)} flights")

    unique.sort(key=lambda f: (f.stops, f.price))
    print(
        f"[COMBINED] {len(unique)} unique flights "
        f"({len(amadeus_flights)} Amadeus + {len(ryanair_flights)} Ryanair "
        f"+ {len(wizzair_flights)} Wizz Air)"
    )
    return unique


REQUEST_TIMEOUT = 20


def handle_message(update: dict, telegram: TelegramClient) -> None:
    """Handle incoming text message."""
    chat_id = update["chat_id"]
    text = update["text"] or ""
    
    logger.info(f"Message from chat {chat_id}: {text[:100]}")

    if text.startswith("/start"):
        telegram.send_message(chat_id=chat_id, text=render_welcome())
        return

    if text.startswith("/help"):
        telegram.send_message(chat_id=chat_id, text=render_help())
        return

    if not text.strip():
        return

    storage = create_storage()

    conversation_history = None
    ctx = storage.get_chat_context(chat_id)
    if ctx:
        conversation_history = [
            {"role": "user", "content": ctx["user_message"]},
            {"role": "assistant", "content": ctx["bot_response"]},
        ]
        logger.info(f"Loaded conversation context for chat {chat_id}")

    try:
        llm_api_key = get_secret(os.environ["SSM_PARAM_LLM_API_KEY"])
        llm = create_llm_client(llm_api_key)
        params = llm.parse_user_query(text, conversation_history)
    except LLMError as e:
        logger.error(f"LLM error: {e}")
        telegram.send_message(
            chat_id=chat_id,
            text=render_error("I couldn't understand your request. Please try rephrasing."),
        )
        return

    if params.suggestions and params.suggested_destinations and params.origin_code:
        keyboard = create_suggestion_keyboard(
            suggestions=params.suggested_destinations,
            origin_code=params.origin_code,
            date_from=params.date_from.isoformat(),
            date_to=params.date_to.isoformat(),
            adults=params.adults,
        )
        bot_reply = render_suggestions(params)
        telegram.send_message(
            chat_id=chat_id,
            text=bot_reply,
            reply_markup=keyboard,
        )
        storage.save_chat_context(chat_id, text, bot_reply)
        return

    if params.need_clarification:
        bot_reply = render_clarification(
            params.clarifying_question or "Please clarify your request.", params
        )
        telegram.send_message(chat_id=chat_id, text=bot_reply)
        storage.save_chat_context(chat_id, text, bot_reply)
        return

    storage.clear_chat_context(chat_id)

    status_msg = telegram.send_message(
        chat_id=chat_id,
        text=render_searching(params),
    )
    status_message_id = status_msg.get("message_id")

    try:
        amadeus_client_id = get_secret(os.environ["SSM_PARAM_AMADEUS_CLIENT_ID"])
        amadeus_client_secret = get_secret(os.environ["SSM_PARAM_AMADEUS_CLIENT_SECRET"])

        flights = search_all_providers(
            params=params,
            amadeus_client_id=amadeus_client_id,
            amadeus_client_secret=amadeus_client_secret,
        )
    except Exception as e:
        logger.error(f"Flight search error: {e}")
        telegram.edit_message_text(
            chat_id=chat_id,
            message_id=status_message_id,
            text=render_error("Failed to fetch flight data. Please try again later."),
        )
        return

    search_id = storage.generate_search_id(params)
    
    logger.info(f"Search {search_id}: found {len(flights)} flights")

    if not flights:
        telegram.edit_message_text(
            chat_id=chat_id,
            message_id=status_message_id,
            text=render_no_results(params.to_dict()),
        )
        return

    try:
        cache = storage.cache_search_results(search_id, flights, params)
    except StorageError as e:
        logger.error(f"Storage error: {e}")
        telegram.edit_message_text(
            chat_id=chat_id,
            message_id=status_message_id,
            text=render_error("Failed to process results. Please try again."),
        )
        return

    page = 1
    page_flights, total_pages, total_results = storage.get_page(search_id, page)
    
    session_id = storage.generate_session_id(chat_id, status_message_id)
    storage.save_pagination_state(chat_id, status_message_id, search_id, page)

    text = render_flights_page(
        flights=page_flights,
        page=page,
        total_pages=total_pages,
        total_results=total_results,
        params=params.to_dict(),
    )

    keyboard = None
    if total_pages > 1:
        keyboard = create_pagination_keyboard(session_id, page, total_pages)

    telegram.edit_message_text(
        chat_id=chat_id,
        message_id=status_message_id,
        text=text,
        reply_markup=keyboard,
    )


def handle_suggestion_callback(
    update: dict, telegram: TelegramClient, callback_data: str
) -> None:
    """Handle destination suggestion button press — run the flight search."""
    chat_id = update["chat_id"]
    message_id = update["message_id"]

    try:
        parts = callback_data.split(":")
        origin = parts[1]
        dest = parts[2]
        df_raw = parts[3]
        dt_raw = parts[4]
        adults = int(parts[5])
        date_from = date.fromisoformat(f"{df_raw[:4]}-{df_raw[4:6]}-{df_raw[6:]}")
        date_to = date.fromisoformat(f"{dt_raw[:4]}-{dt_raw[4:6]}-{dt_raw[6:]}")
    except (IndexError, ValueError) as e:
        logger.error(f"Bad suggestion callback: {callback_data} — {e}")
        telegram.send_message(
            chat_id=chat_id,
            text=render_error("Invalid suggestion. Please try again."),
        )
        return

    params = SearchParams(
        origin_text=origin,
        destination_text=dest,
        origin_code=origin,
        destination_code=dest,
        date_from=date_from,
        date_to=date_to,
        adults=adults,
    )

    status_msg = telegram.send_message(
        chat_id=chat_id,
        text=render_searching(params),
    )
    status_message_id = status_msg.get("message_id")

    try:
        amadeus_client_id = get_secret(os.environ["SSM_PARAM_AMADEUS_CLIENT_ID"])
        amadeus_client_secret = get_secret(os.environ["SSM_PARAM_AMADEUS_CLIENT_SECRET"])

        flights = search_all_providers(
            params=params,
            amadeus_client_id=amadeus_client_id,
            amadeus_client_secret=amadeus_client_secret,
        )
    except Exception as e:
        logger.error(f"Suggestion search error: {e}")
        telegram.edit_message_text(
            chat_id=chat_id,
            message_id=status_message_id,
            text=render_error("Failed to fetch flight data. Please try again later."),
        )
        return

    storage = create_storage()
    search_id = storage.generate_search_id(params)

    if not flights:
        telegram.edit_message_text(
            chat_id=chat_id,
            message_id=status_message_id,
            text=render_no_results(params.to_dict()),
        )
        return

    try:
        storage.cache_search_results(search_id, flights, params)
    except StorageError as e:
        logger.error(f"Storage error: {e}")
        telegram.edit_message_text(
            chat_id=chat_id,
            message_id=status_message_id,
            text=render_error("Failed to process results. Please try again."),
        )
        return

    page = 1
    page_flights, total_pages, total_results = storage.get_page(search_id, page)

    session_id = storage.generate_session_id(chat_id, status_message_id)
    storage.save_pagination_state(chat_id, status_message_id, search_id, page)

    text = render_flights_page(
        flights=page_flights,
        page=page,
        total_pages=total_pages,
        total_results=total_results,
        params=params.to_dict(),
    )

    keyboard = None
    if total_pages > 1:
        keyboard = create_pagination_keyboard(session_id, page, total_pages)

    telegram.edit_message_text(
        chat_id=chat_id,
        message_id=status_message_id,
        text=text,
        reply_markup=keyboard,
    )


def handle_callback_query(update: dict, telegram: TelegramClient) -> None:
    """Handle callback query from inline keyboard (pagination or suggestions)."""
    callback_query_id = update["callback_query_id"]
    callback_data = update["callback_data"]
    chat_id = update["chat_id"]
    message_id = update["message_id"]
    
    logger.info(f"Callback from chat {chat_id}: {callback_data}")

    if callback_data and callback_data.startswith("sg:"):
        telegram.answer_callback_query(callback_query_id)
        handle_suggestion_callback(update, telegram, callback_data)
        return

    try:
        parsed = CallbackData.decode(callback_data)
    except Exception as e:
        logger.error(f"Failed to parse callback data: {e}")
        telegram.answer_callback_query(callback_query_id, text="Invalid action")
        return

    if parsed.action == CallbackAction.NOOP:
        telegram.answer_callback_query(callback_query_id)
        return

    storage = create_storage()
    state = storage.get_pagination_state(parsed.session_id)
    
    if not state:
        telegram.answer_callback_query(
            callback_query_id,
            text="Session expired. Please search again.",
            show_alert=True,
        )
        return

    cache = storage.get_cached_search(state.search_id)
    if not cache:
        telegram.answer_callback_query(
            callback_query_id,
            text="Results expired. Please search again.",
            show_alert=True,
        )
        return

    if parsed.action == CallbackAction.PREV:
        new_page = max(1, state.page - 1)
    elif parsed.action == CallbackAction.NEXT:
        new_page = min(cache.total_pages, state.page + 1)
    else:
        new_page = state.page

    if new_page == state.page:
        telegram.answer_callback_query(callback_query_id)
        return

    storage.update_pagination_page(parsed.session_id, new_page)
    
    page_flights, total_pages, total_results = storage.get_page(state.search_id, new_page)

    text = render_flights_page(
        flights=page_flights,
        page=new_page,
        total_pages=total_pages,
        total_results=total_results,
        params=cache.params,
    )

    keyboard = create_pagination_keyboard(parsed.session_id, new_page, total_pages)

    try:
        telegram.edit_message_text(
            chat_id=chat_id,
            message_id=message_id,
            text=text,
            reply_markup=keyboard,
        )
    except TelegramError as e:
        if "message is not modified" not in str(e).lower():
            raise

    telegram.answer_callback_query(callback_query_id)
