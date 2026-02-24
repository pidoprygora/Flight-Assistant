"""Telegram Bot API client."""

import json
import logging
from typing import Any, Optional

import requests

logger = logging.getLogger(__name__)

TELEGRAM_API_BASE = "https://api.telegram.org/bot"
REQUEST_TIMEOUT = 10


class TelegramError(Exception):
    """Error from Telegram API."""
    pass


class TelegramClient:
    """Client for Telegram Bot API."""

    def __init__(self, token: str):
        self.token = token
        self.base_url = f"{TELEGRAM_API_BASE}{token}"

    def send_message(
        self,
        chat_id: int,
        text: str,
        parse_mode: str = "HTML",
        reply_markup: Optional[dict] = None,
        disable_web_page_preview: bool = True,
    ) -> dict:
        """Send a text message."""
        payload = {
            "chat_id": chat_id,
            "text": text,
            "parse_mode": parse_mode,
            "disable_web_page_preview": disable_web_page_preview,
        }
        
        if reply_markup:
            payload["reply_markup"] = json.dumps(reply_markup)

        return self._make_request("sendMessage", payload)

    def edit_message_text(
        self,
        chat_id: int,
        message_id: int,
        text: str,
        parse_mode: str = "HTML",
        reply_markup: Optional[dict] = None,
        disable_web_page_preview: bool = True,
    ) -> dict:
        """Edit an existing message."""
        payload = {
            "chat_id": chat_id,
            "message_id": message_id,
            "text": text,
            "parse_mode": parse_mode,
            "disable_web_page_preview": disable_web_page_preview,
        }
        
        if reply_markup:
            payload["reply_markup"] = json.dumps(reply_markup)

        return self._make_request("editMessageText", payload)

    def answer_callback_query(
        self,
        callback_query_id: str,
        text: Optional[str] = None,
        show_alert: bool = False,
    ) -> dict:
        """Answer a callback query from inline keyboard."""
        payload = {
            "callback_query_id": callback_query_id,
            "show_alert": show_alert,
        }
        
        if text:
            payload["text"] = text

        return self._make_request("answerCallbackQuery", payload)

    def _make_request(self, method: str, payload: dict) -> dict:
        """Make a request to Telegram API."""
        url = f"{self.base_url}/{method}"
        
        logger.debug(f"Telegram API request: {method}")
        
        try:
            response = requests.post(
                url,
                data=payload,
                timeout=REQUEST_TIMEOUT,
            )
        except requests.RequestException as e:
            logger.error(f"Telegram API request failed: {e}")
            raise TelegramError(f"Request failed: {e}")

        try:
            data = response.json()
        except ValueError:
            logger.error(f"Invalid JSON response: {response.text[:200]}")
            raise TelegramError("Invalid response from Telegram")

        if not data.get("ok"):
            error_code = data.get("error_code", "unknown")
            description = data.get("description", "Unknown error")
            logger.error(f"Telegram API error: {error_code} - {description}")
            raise TelegramError(f"Telegram error {error_code}: {description}")

        return data.get("result", {})


def create_pagination_keyboard(
    session_id: str,
    current_page: int,
    total_pages: int,
) -> dict:
    """Create inline keyboard for pagination."""
    from models import CallbackAction, CallbackData
    
    buttons = []
    
    if current_page > 1:
        prev_callback = CallbackData(
            action=CallbackAction.PREV,
            session_id=session_id,
        )
        buttons.append({
            "text": "◀️ Prev",
            "callback_data": prev_callback.encode(),
        })
    else:
        noop_callback = CallbackData(
            action=CallbackAction.NOOP,
            session_id=session_id,
        )
        buttons.append({
            "text": "◀️",
            "callback_data": noop_callback.encode(),
        })

    page_callback = CallbackData(
        action=CallbackAction.NOOP,
        session_id=session_id,
    )
    buttons.append({
        "text": f"📄 {current_page}/{total_pages}",
        "callback_data": page_callback.encode(),
    })

    if current_page < total_pages:
        next_callback = CallbackData(
            action=CallbackAction.NEXT,
            session_id=session_id,
        )
        buttons.append({
            "text": "Next ▶️",
            "callback_data": next_callback.encode(),
        })
    else:
        noop_callback = CallbackData(
            action=CallbackAction.NOOP,
            session_id=session_id,
        )
        buttons.append({
            "text": "▶️",
            "callback_data": noop_callback.encode(),
        })

    return {
        "inline_keyboard": [buttons]
    }


def create_suggestion_keyboard(
    suggestions: list[dict],
    origin_code: str,
    date_from: str,
    date_to: str,
    adults: int,
) -> dict:
    """Create inline keyboard with destination suggestions (2 per row)."""
    rows: list[list[dict]] = []
    row: list[dict] = []

    for sug in suggestions:
        city = sug.get("city", "")
        code = sug.get("code", "")
        if not code:
            continue

        df = date_from.replace("-", "")
        dt = date_to.replace("-", "")
        callback = f"sg:{origin_code}:{code}:{df}:{dt}:{adults}"

        row.append({
            "text": f"🛫 {city} ({code})",
            "callback_data": callback,
        })

        if len(row) == 2:
            rows.append(row)
            row = []

    if row:
        rows.append(row)

    return {"inline_keyboard": rows}


def validate_webhook_secret(headers: dict, expected_secret: str) -> bool:
    """Validate the webhook secret token from headers."""
    secret = headers.get("x-telegram-bot-api-secret-token", "")
    return secret == expected_secret


def parse_update(body: dict) -> dict:
    """Parse Telegram update and extract relevant info."""
    update_id = body.get("update_id")
    
    result = {
        "update_id": update_id,
        "type": None,
        "chat_id": None,
        "message_id": None,
        "text": None,
        "callback_query_id": None,
        "callback_data": None,
        "from_user": None,
    }

    if "message" in body:
        message = body["message"]
        result["type"] = "message"
        result["chat_id"] = message.get("chat", {}).get("id")
        result["message_id"] = message.get("message_id")
        result["text"] = message.get("text", "")
        result["from_user"] = message.get("from", {})
        
    elif "callback_query" in body:
        callback = body["callback_query"]
        result["type"] = "callback_query"
        result["callback_query_id"] = callback.get("id")
        result["callback_data"] = callback.get("data")
        result["from_user"] = callback.get("from", {})
        
        if "message" in callback:
            msg = callback["message"]
            result["chat_id"] = msg.get("chat", {}).get("id")
            result["message_id"] = msg.get("message_id")

    return result


def create_telegram_client(token: str) -> TelegramClient:
    """Factory function to create Telegram client."""
    return TelegramClient(token)
