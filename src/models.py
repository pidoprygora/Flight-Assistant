"""Data models for the Flight Assistant bot."""

from dataclasses import dataclass, field
from datetime import date
from enum import Enum
from typing import Optional
import json


class CabinClass(str, Enum):
    ECONOMY = "economy"
    BUSINESS = "business"
    FIRST = "first"


@dataclass
class SearchParams:
    """Parsed search parameters from user query."""
    origin_text: str
    destination_text: str
    origin_code: Optional[str]
    destination_code: Optional[str]
    date_from: date
    date_to: date
    adults: int = 1
    cabin_class: CabinClass = CabinClass.ECONOMY
    currency: str = "EUR"
    locale: str = "en"
    need_clarification: bool = False
    clarifying_question: Optional[str] = None
    suggestions: bool = False
    suggestion_message: Optional[str] = None
    suggested_destinations: Optional[list[dict]] = None
    airline_filter: Optional[str] = None

    @classmethod
    def from_dict(cls, data: dict) -> "SearchParams":
        """Create SearchParams from dictionary."""
        return cls(
            origin_text=data.get("origin_text", ""),
            destination_text=data.get("destination_text", ""),
            origin_code=data.get("origin_code"),
            destination_code=data.get("destination_code"),
            date_from=date.fromisoformat(data["date_from"]),
            date_to=date.fromisoformat(data["date_to"]),
            adults=data.get("adults", 1),
            cabin_class=CabinClass(data.get("cabin_class", "economy")),
            currency=data.get("currency", "EUR"),
            locale=data.get("locale", "en"),
            need_clarification=data.get("need_clarification", False),
            clarifying_question=data.get("clarifying_question"),
            suggestions=data.get("suggestions", False),
            suggestion_message=data.get("suggestion_message"),
            suggested_destinations=data.get("suggested_destinations"),
            airline_filter=data.get("airline_filter"),
        )

    def to_dict(self) -> dict:
        """Convert to dictionary."""
        return {
            "origin_text": self.origin_text,
            "destination_text": self.destination_text,
            "origin_code": self.origin_code,
            "destination_code": self.destination_code,
            "date_from": self.date_from.isoformat(),
            "date_to": self.date_to.isoformat(),
            "adults": self.adults,
            "cabin_class": self.cabin_class.value,
            "currency": self.currency,
            "locale": self.locale,
            "need_clarification": self.need_clarification,
            "clarifying_question": self.clarifying_question,
            "suggestions": self.suggestions,
            "suggestion_message": self.suggestion_message,
            "suggested_destinations": self.suggested_destinations,
            "airline_filter": self.airline_filter,
        }


@dataclass
class Flight:
    """Normalized flight data."""
    airline: str
    airline_code: str
    flight_number: str
    origin: str
    destination: str
    departure_date: str
    departure_time: str
    arrival_date: str
    arrival_time: str
    duration_minutes: int
    stops: int
    price: float
    currency: str
    cabin_class: str
    booking_url: Optional[str] = None
    raw_data: dict = field(default_factory=dict)

    def to_dict(self) -> dict:
        """Convert to dictionary for storage."""
        return {
            "airline": self.airline,
            "airline_code": self.airline_code,
            "flight_number": self.flight_number,
            "origin": self.origin,
            "destination": self.destination,
            "departure_date": self.departure_date,
            "departure_time": self.departure_time,
            "arrival_date": self.arrival_date,
            "arrival_time": self.arrival_time,
            "duration_minutes": self.duration_minutes,
            "stops": self.stops,
            "price": self.price,
            "currency": self.currency,
            "cabin_class": self.cabin_class,
            "booking_url": self.booking_url,
        }

    @classmethod
    def from_dict(cls, data: dict) -> "Flight":
        """Create Flight from dictionary."""
        return cls(
            airline=data.get("airline", ""),
            airline_code=data.get("airline_code", ""),
            flight_number=data.get("flight_number", ""),
            origin=data.get("origin", ""),
            destination=data.get("destination", ""),
            departure_date=data.get("departure_date", ""),
            departure_time=data.get("departure_time", ""),
            arrival_date=data.get("arrival_date", ""),
            arrival_time=data.get("arrival_time", ""),
            duration_minutes=data.get("duration_minutes", 0),
            stops=data.get("stops", 0),
            price=data.get("price", 0.0),
            currency=data.get("currency", "EUR"),
            cabin_class=data.get("cabin_class", "economy"),
            booking_url=data.get("booking_url"),
        )


@dataclass
class PaginationState:
    """Pagination state for a Telegram message."""
    session_id: str
    search_id: str
    page: int
    page_size: int
    ttl: int

    def to_dict(self) -> dict:
        """Convert to dictionary for DynamoDB."""
        return {
            "session_id": self.session_id,
            "search_id": self.search_id,
            "page": self.page,
            "page_size": self.page_size,
            "ttl": self.ttl,
        }

    @classmethod
    def from_dict(cls, data: dict) -> "PaginationState":
        """Create PaginationState from dictionary."""
        return cls(
            session_id=data["session_id"],
            search_id=data["search_id"],
            page=int(data["page"]),
            page_size=int(data["page_size"]),
            ttl=int(data["ttl"]),
        )


@dataclass
class SearchCache:
    """Cached search results."""
    search_id: str
    pages: list[list[dict]]
    total_pages: int
    total_results: int
    ttl: int
    params: dict = field(default_factory=dict)

    def to_dict(self) -> dict:
        """Convert to dictionary for DynamoDB."""
        return {
            "search_id": self.search_id,
            "pages": json.dumps(self.pages),
            "total_pages": self.total_pages,
            "total_results": self.total_results,
            "ttl": self.ttl,
            "params": json.dumps(self.params),
        }

    @classmethod
    def from_dict(cls, data: dict) -> "SearchCache":
        """Create SearchCache from dictionary."""
        pages = data.get("pages", "[]")
        if isinstance(pages, str):
            pages = json.loads(pages)
        
        params = data.get("params", "{}")
        if isinstance(params, str):
            params = json.loads(params)
            
        return cls(
            search_id=data["search_id"],
            pages=pages,
            total_pages=int(data["total_pages"]),
            total_results=int(data["total_results"]),
            ttl=int(data["ttl"]),
            params=params,
        )


class CallbackAction(str, Enum):
    """Callback action types."""
    PREV = "prev"
    NEXT = "next"
    NOOP = "noop"


@dataclass
class CallbackData:
    """Parsed callback data from inline button."""
    action: CallbackAction
    session_id: str

    def encode(self) -> str:
        """Encode callback data to string (must be < 64 bytes)."""
        action_char = self.action.value[0]
        return f"p:{action_char}|s:{self.session_id}"

    @classmethod
    def decode(cls, data: str) -> "CallbackData":
        """Decode callback data from string."""
        parts = data.split("|")
        action_part = parts[0].split(":")[1]
        session_id = parts[1].split(":")[1]
        
        action_map = {
            "p": CallbackAction.PREV,
            "n": CallbackAction.NEXT,
            "x": CallbackAction.NOOP,
        }
        
        return cls(
            action=action_map.get(action_part, CallbackAction.NOOP),
            session_id=session_id,
        )
