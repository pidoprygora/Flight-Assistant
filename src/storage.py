"""DynamoDB storage for cache and pagination state."""

import hashlib
import json
import logging
import os
import time
from typing import Optional

import boto3
from botocore.exceptions import ClientError

from models import Flight, PaginationState, SearchCache, SearchParams

logger = logging.getLogger(__name__)

TTL_SECONDS = 1800
PAGE_SIZE = 5


class StorageError(Exception):
    """Error during storage operations."""
    pass


class DynamoDBStorage:
    """DynamoDB storage for flight search cache and pagination state."""

    def __init__(
        self,
        cache_table_name: Optional[str] = None,
        pagination_table_name: Optional[str] = None,
        dynamodb_resource=None,
    ):
        self.cache_table_name = cache_table_name or os.environ.get(
            "CACHE_TABLE_NAME", "FlightSearchCache"
        )
        self.pagination_table_name = pagination_table_name or os.environ.get(
            "PAGINATION_TABLE_NAME", "TelegramPaginationState"
        )
        
        self.dynamodb = dynamodb_resource or boto3.resource("dynamodb")
        self.cache_table = self.dynamodb.Table(self.cache_table_name)
        self.pagination_table = self.dynamodb.Table(self.pagination_table_name)

    def generate_search_id(self, params: SearchParams) -> str:
        """Generate a unique search ID based on search parameters."""
        key_parts = [
            params.origin_code or params.origin_text,
            params.destination_code or params.destination_text,
            params.date_from.isoformat(),
            params.date_to.isoformat(),
            str(params.adults),
            params.currency,
        ]
        key_string = "|".join(key_parts)
        return hashlib.sha256(key_string.encode()).hexdigest()[:16]

    def generate_session_id(self, chat_id: int, message_id: int) -> str:
        """Generate session ID from chat and message IDs."""
        combined = f"{chat_id}:{message_id}"
        return hashlib.sha256(combined.encode()).hexdigest()[:12]

    def cache_search_results(
        self,
        search_id: str,
        flights: list[Flight],
        params: SearchParams,
        page_size: int = PAGE_SIZE,
    ) -> SearchCache:
        """Cache search results with pagination."""
        flight_dicts = [f.to_dict() for f in flights]
        pages = [
            flight_dicts[i:i + page_size]
            for i in range(0, len(flight_dicts), page_size)
        ]
        
        if not pages:
            pages = [[]]

        ttl = int(time.time()) + TTL_SECONDS

        cache = SearchCache(
            search_id=search_id,
            pages=pages,
            total_pages=len(pages),
            total_results=len(flights),
            ttl=ttl,
            params=params.to_dict(),
        )

        try:
            self.cache_table.put_item(Item=cache.to_dict())
            logger.info(
                f"Cached search {search_id}: {cache.total_results} results, "
                f"{cache.total_pages} pages"
            )
        except ClientError as e:
            logger.error(f"Failed to cache search results: {e}")
            raise StorageError(f"Failed to cache results: {e}")

        return cache

    def get_cached_search(self, search_id: str) -> Optional[SearchCache]:
        """Retrieve cached search results."""
        try:
            response = self.cache_table.get_item(Key={"search_id": search_id})
            item = response.get("Item")
            
            if not item:
                logger.debug(f"Cache miss for search {search_id}")
                return None
            
            cache = SearchCache.from_dict(item)
            
            if cache.ttl < int(time.time()):
                logger.debug(f"Cache expired for search {search_id}")
                return None
            
            logger.debug(f"Cache hit for search {search_id}")
            return cache
            
        except ClientError as e:
            logger.error(f"Failed to get cached search: {e}")
            return None

    def get_page(self, search_id: str, page: int) -> tuple[list[dict], int, int]:
        """
        Get a specific page of results.
        
        Returns: (flights, total_pages, total_results)
        """
        cache = self.get_cached_search(search_id)
        
        if not cache:
            return [], 0, 0
        
        page_index = max(0, min(page - 1, cache.total_pages - 1))
        flights = cache.pages[page_index] if cache.pages else []
        
        return flights, cache.total_pages, cache.total_results

    def save_pagination_state(
        self,
        chat_id: int,
        message_id: int,
        search_id: str,
        page: int,
        page_size: int = PAGE_SIZE,
    ) -> PaginationState:
        """Save pagination state for a message."""
        session_id = self.generate_session_id(chat_id, message_id)
        ttl = int(time.time()) + TTL_SECONDS

        state = PaginationState(
            session_id=session_id,
            search_id=search_id,
            page=page,
            page_size=page_size,
            ttl=ttl,
        )

        try:
            self.pagination_table.put_item(Item=state.to_dict())
            logger.debug(f"Saved pagination state: {session_id}, page {page}")
        except ClientError as e:
            logger.error(f"Failed to save pagination state: {e}")
            raise StorageError(f"Failed to save pagination state: {e}")

        return state

    def get_pagination_state(self, session_id: str) -> Optional[PaginationState]:
        """Retrieve pagination state."""
        try:
            response = self.pagination_table.get_item(
                Key={"session_id": session_id}
            )
            item = response.get("Item")
            
            if not item:
                logger.debug(f"No pagination state for {session_id}")
                return None
            
            state = PaginationState.from_dict(item)
            
            if state.ttl < int(time.time()):
                logger.debug(f"Pagination state expired for {session_id}")
                return None
            
            return state
            
        except ClientError as e:
            logger.error(f"Failed to get pagination state: {e}")
            return None

    def update_pagination_page(self, session_id: str, new_page: int) -> bool:
        """Update the page number in pagination state."""
        try:
            ttl = int(time.time()) + TTL_SECONDS
            
            self.pagination_table.update_item(
                Key={"session_id": session_id},
                UpdateExpression="SET page = :page, #ttl = :ttl",
                ExpressionAttributeNames={"#ttl": "ttl"},
                ExpressionAttributeValues={
                    ":page": new_page,
                    ":ttl": ttl,
                },
            )
            logger.debug(f"Updated pagination {session_id} to page {new_page}")
            return True
            
        except ClientError as e:
            logger.error(f"Failed to update pagination page: {e}")
            return False


    CONTEXT_TTL = 300  # 5 minutes — short-lived conversation memory

    def save_chat_context(
        self, chat_id: int, user_message: str, bot_response: str
    ) -> None:
        """Save recent conversation exchange for follow-up understanding."""
        key = f"ctx_{chat_id}"
        ttl = int(time.time()) + self.CONTEXT_TTL
        try:
            self.cache_table.put_item(Item={
                "search_id": key,
                "user_message": user_message,
                "bot_response": bot_response,
                "ttl": ttl,
            })
        except ClientError as e:
            logger.warning(f"Failed to save chat context: {e}")

    def get_chat_context(self, chat_id: int) -> Optional[dict]:
        """Retrieve recent conversation context if it exists and hasn't expired."""
        key = f"ctx_{chat_id}"
        try:
            response = self.cache_table.get_item(Key={"search_id": key})
            item = response.get("Item")
            if not item:
                return None
            if int(item.get("ttl", 0)) < int(time.time()):
                return None
            return {
                "user_message": item.get("user_message", ""),
                "bot_response": item.get("bot_response", ""),
            }
        except ClientError as e:
            logger.warning(f"Failed to get chat context: {e}")
            return None

    def clear_chat_context(self, chat_id: int) -> None:
        """Remove conversation context after a successful search."""
        key = f"ctx_{chat_id}"
        try:
            self.cache_table.delete_item(Key={"search_id": key})
        except ClientError:
            pass


def create_storage() -> DynamoDBStorage:
    """Factory function to create storage instance."""
    return DynamoDBStorage()
