"""Pytest configuration and fixtures."""

import sys
import os

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', 'src'))

import pytest


@pytest.fixture
def sample_flight():
    """Sample flight data."""
    return {
        "airline": "Lufthansa",
        "airline_code": "LH",
        "flight_number": "456",
        "origin": "FRA",
        "destination": "JFK",
        "departure_date": "2026-07-01",
        "departure_time": "10:30",
        "arrival_date": "2026-07-01",
        "arrival_time": "18:30",
        "duration_minutes": 480,
        "stops": 0,
        "price": 599.99,
        "currency": "EUR",
        "cabin_class": "economy",
    }


@pytest.fixture
def sample_search_params():
    """Sample search parameters."""
    return {
        "origin_text": "Krakow",
        "destination_text": "Rome",
        "origin_code": "KRK",
        "destination_code": "FCO",
        "date_from": "2026-06-24",
        "date_to": "2026-06-26",
        "adults": 1,
        "cabin_class": "economy",
        "currency": "EUR",
        "locale": "en",
        "need_clarification": False,
        "clarifying_question": None,
    }


@pytest.fixture
def sample_message_update():
    """Sample Telegram message update."""
    return {
        "update_id": 123456789,
        "message": {
            "message_id": 100,
            "from": {
                "id": 12345678,
                "is_bot": False,
                "first_name": "John",
                "username": "johndoe",
                "language_code": "en",
            },
            "chat": {
                "id": 12345678,
                "first_name": "John",
                "username": "johndoe",
                "type": "private",
            },
            "date": 1771840800,
            "text": "all flights from Krakow to Rome for 24-26 June",
        }
    }


@pytest.fixture
def sample_callback_update():
    """Sample Telegram callback query update."""
    return {
        "update_id": 123456790,
        "callback_query": {
            "id": "callback-query-id-123",
            "from": {
                "id": 12345678,
                "is_bot": False,
                "first_name": "John",
                "username": "johndoe",
                "language_code": "en",
            },
            "message": {
                "message_id": 101,
                "from": {
                    "id": 987654321,
                    "is_bot": True,
                    "first_name": "FlightAssistant",
                    "username": "flight_assistant_bot",
                },
                "chat": {
                    "id": 12345678,
                    "first_name": "John",
                    "username": "johndoe",
                    "type": "private",
                },
                "date": 1771840800,
                "text": "Flight results...",
            },
            "chat_instance": "chat-instance-123",
            "data": "p:n|s:abc123def456",
        }
    }
