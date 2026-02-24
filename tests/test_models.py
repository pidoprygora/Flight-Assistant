"""Tests for data models."""

import pytest
from datetime import date

import sys
sys.path.insert(0, 'src')

from models import (
    CallbackAction,
    CallbackData,
    CabinClass,
    Flight,
    PaginationState,
    SearchCache,
    SearchParams,
)


class TestSearchParams:
    def test_from_dict(self):
        data = {
            "origin_text": "Krakow",
            "destination_text": "Rome",
            "origin_code": "KRK",
            "destination_code": "FCO",
            "date_from": "2026-06-24",
            "date_to": "2026-06-26",
            "adults": 2,
            "cabin_class": "business",
            "currency": "USD",
            "locale": "en",
            "need_clarification": False,
            "clarifying_question": None,
        }
        
        params = SearchParams.from_dict(data)
        
        assert params.origin_text == "Krakow"
        assert params.destination_text == "Rome"
        assert params.origin_code == "KRK"
        assert params.destination_code == "FCO"
        assert params.date_from == date(2026, 6, 24)
        assert params.date_to == date(2026, 6, 26)
        assert params.adults == 2
        assert params.cabin_class == CabinClass.BUSINESS
        assert params.currency == "USD"

    def test_to_dict(self):
        params = SearchParams(
            origin_text="Berlin",
            destination_text="Paris",
            origin_code="BER",
            destination_code="CDG",
            date_from=date(2026, 7, 1),
            date_to=date(2026, 7, 3),
        )
        
        data = params.to_dict()
        
        assert data["origin_code"] == "BER"
        assert data["destination_code"] == "CDG"
        assert data["date_from"] == "2026-07-01"
        assert data["date_to"] == "2026-07-03"
        assert data["adults"] == 1
        assert data["cabin_class"] == "economy"


class TestFlight:
    def test_to_dict_and_from_dict(self):
        flight = Flight(
            airline="Lufthansa",
            airline_code="LH",
            flight_number="123",
            origin="FRA",
            destination="JFK",
            departure_date="2026-07-01",
            departure_time="10:30",
            arrival_date="2026-07-01",
            arrival_time="14:30",
            duration_minutes=480,
            stops=0,
            price=599.99,
            currency="EUR",
            cabin_class="economy",
        )
        
        data = flight.to_dict()
        restored = Flight.from_dict(data)
        
        assert restored.airline == "Lufthansa"
        assert restored.price == 599.99
        assert restored.duration_minutes == 480


class TestCallbackData:
    def test_encode_decode_prev(self):
        original = CallbackData(
            action=CallbackAction.PREV,
            session_id="abc123def456",
        )
        
        encoded = original.encode()
        decoded = CallbackData.decode(encoded)
        
        assert len(encoded) < 64
        assert decoded.action == CallbackAction.PREV
        assert decoded.session_id == "abc123def456"

    def test_encode_decode_next(self):
        original = CallbackData(
            action=CallbackAction.NEXT,
            session_id="xyz789",
        )
        
        encoded = original.encode()
        decoded = CallbackData.decode(encoded)
        
        assert decoded.action == CallbackAction.NEXT
        assert decoded.session_id == "xyz789"

    def test_callback_data_under_64_bytes(self):
        cb = CallbackData(
            action=CallbackAction.NEXT,
            session_id="a" * 40,
        )
        encoded = cb.encode()
        assert len(encoded.encode('utf-8')) < 64


class TestPaginationState:
    def test_to_dict_from_dict(self):
        state = PaginationState(
            session_id="session123",
            search_id="search456",
            page=3,
            page_size=5,
            ttl=1700000000,
        )
        
        data = state.to_dict()
        restored = PaginationState.from_dict(data)
        
        assert restored.session_id == "session123"
        assert restored.search_id == "search456"
        assert restored.page == 3


class TestSearchCache:
    def test_to_dict_from_dict(self):
        cache = SearchCache(
            search_id="search123",
            pages=[[{"price": 100}], [{"price": 200}]],
            total_pages=2,
            total_results=2,
            ttl=1700000000,
            params={"origin_code": "KRK"},
        )
        
        data = cache.to_dict()
        restored = SearchCache.from_dict(data)
        
        assert restored.search_id == "search123"
        assert restored.total_pages == 2
        assert len(restored.pages) == 2
        assert restored.params["origin_code"] == "KRK"
