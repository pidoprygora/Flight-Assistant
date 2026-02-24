"""Tests for message rendering."""

import sys
sys.path.insert(0, 'src')

from render import (
    render_flight,
    render_flights_page,
    render_no_results,
    render_clarification,
    render_welcome,
    render_help,
    render_error,
)


class TestRenderFlight:
    def test_render_flight_direct(self):
        flight = {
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
        
        result = render_flight(flight, 1)
        
        assert "Lufthansa" in result
        assert "LH456" in result
        assert "FRA → JFK" in result
        assert "599.99 EUR" in result
        assert "Direct" in result
        assert "8h 0m" in result

    def test_render_flight_with_stops(self):
        flight = {
            "airline": "KLM",
            "airline_code": "KL",
            "flight_number": "789",
            "origin": "AMS",
            "destination": "LAX",
            "departure_date": "2026-07-01",
            "departure_time": "09:00",
            "arrival_date": "2026-07-01",
            "arrival_time": "20:00",
            "duration_minutes": 720,
            "stops": 1,
            "price": 899.00,
            "currency": "USD",
            "cabin_class": "business",
        }
        
        result = render_flight(flight, 2)
        
        assert "KLM" in result
        assert "1 stop" in result
        assert "12h 0m" in result


class TestRenderFlightsPage:
    def test_render_page_with_results(self):
        flights = [
            {
                "airline": "Ryanair",
                "airline_code": "FR",
                "flight_number": "123",
                "origin": "KRK",
                "destination": "FCO",
                "departure_date": "2026-06-24",
                "departure_time": "08:00",
                "arrival_date": "2026-06-24",
                "arrival_time": "10:30",
                "duration_minutes": 150,
                "stops": 0,
                "price": 49.99,
                "currency": "EUR",
                "cabin_class": "economy",
            }
        ]
        params = {
            "origin_code": "KRK",
            "destination_code": "FCO",
            "date_from": "2026-06-24",
            "date_to": "2026-06-26",
        }
        
        result = render_flights_page(flights, page=1, total_pages=3, total_results=15, params=params)
        
        assert "KRK → FCO" in result
        assert "Ryanair" in result
        assert "49.99 EUR" in result
        assert "Showing 1 of 15 results" in result

    def test_render_empty_page(self):
        result = render_flights_page([], page=1, total_pages=0, total_results=0)
        
        assert "No flights found" in result


class TestRenderNoResults:
    def test_no_results_with_params(self):
        params = {
            "origin_code": "WAW",
            "destination_code": "BCN",
            "date_from": "2026-08-01",
            "date_to": "2026-08-03",
        }
        
        result = render_no_results(params)
        
        assert "No flights found" in result
        assert "WAW → BCN" in result

    def test_no_results_without_params(self):
        result = render_no_results()
        
        assert "No flights found" in result


class TestRenderClarification:
    def test_clarification_message(self):
        result = render_clarification("Please provide the airport code for 'Berlin'.")
        
        assert "clarification" in result.lower()
        assert "Berlin" in result


class TestRenderWelcome:
    def test_welcome_message(self):
        result = render_welcome()
        
        assert "Welcome" in result
        assert "Flight Assistant" in result
        assert "Example" in result


class TestRenderHelp:
    def test_help_message(self):
        result = render_help()
        
        assert "How to use" in result
        assert "/start" in result
        assert "/help" in result


class TestRenderError:
    def test_error_message(self):
        result = render_error("Something went wrong")
        
        assert "Error" in result
        assert "Something went wrong" in result
