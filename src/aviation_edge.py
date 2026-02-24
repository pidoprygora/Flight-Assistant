"""Amadeus API client for flight search."""

import logging
import re
import time
from datetime import date, timedelta
from typing import Optional

import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

from models import Flight

logger = logging.getLogger(__name__)

AMADEUS_TEST_URL = "https://test.api.amadeus.com"
AMADEUS_PROD_URL = "https://api.amadeus.com"
REQUEST_TIMEOUT = 20
MAX_RETRIES = 2
BACKOFF_FACTOR = 0.3
MAX_OFFERS_PER_DATE = 50


class AviationEdgeError(Exception):
    """Error from flight search API."""
    pass


class AmadeusClient:
    """Client for Amadeus Flight Offers Search API."""

    def __init__(self, client_id: str, client_secret: str, use_production: bool = False):
        self.client_id = client_id
        self.client_secret = client_secret
        self.base_url = AMADEUS_PROD_URL if use_production else AMADEUS_TEST_URL
        self.session = self._create_session()
        self._access_token: Optional[str] = None
        self._token_expires_at: float = 0

    def _create_session(self) -> requests.Session:
        session = requests.Session()
        retry_strategy = Retry(
            total=MAX_RETRIES,
            backoff_factor=BACKOFF_FACTOR,
            status_forcelist=[500, 502, 503, 504],
            allowed_methods=["GET", "POST"],
        )
        adapter = HTTPAdapter(max_retries=retry_strategy)
        session.mount("https://", adapter)
        return session

    def _get_access_token(self) -> str:
        if self._access_token and time.time() < self._token_expires_at - 60:
            return self._access_token

        url = f"{self.base_url}/v1/security/oauth2/token"
        data = {
            "grant_type": "client_credentials",
            "client_id": self.client_id,
            "client_secret": self.client_secret,
        }

        try:
            response = self.session.post(url, data=data, timeout=REQUEST_TIMEOUT)
        except requests.RequestException as e:
            raise AviationEdgeError(f"Failed to authenticate with Amadeus: {e}")

        if response.status_code != 200:
            raise AviationEdgeError(
                f"Amadeus auth failed (HTTP {response.status_code}): {response.text[:300]}"
            )

        token_data = response.json()
        self._access_token = token_data["access_token"]
        self._token_expires_at = time.time() + token_data.get("expires_in", 1799)
        return self._access_token

    def search_flights(
        self,
        dep_iata: str,
        arr_iata: str,
        date_from: date,
        date_to: date,
        adults: int = 1,
        currency: str = "EUR",
    ) -> list[Flight]:
        """Search for flights across a date range."""
        all_flights: list[Flight] = []
        current_date = date_from

        logger.info(
            f"Searching flights {dep_iata} -> {arr_iata} "
            f"from {date_from} to {date_to} (Amadeus API)"
        )

        token = self._get_access_token()

        while current_date <= date_to:
            try:
                flights = self._fetch_offers_for_date(
                    dep_iata=dep_iata,
                    arr_iata=arr_iata,
                    flight_date=current_date,
                    adults=adults,
                    currency=currency,
                    token=token,
                )
                all_flights.extend(flights)
                logger.info(f"Found {len(flights)} offers for {current_date}")
            except AviationEdgeError as e:
                logger.warning(f"Failed to fetch flights for {current_date}: {e}")

            current_date += timedelta(days=1)

            if current_date <= date_to:
                time.sleep(0.1)

        all_flights.sort(key=lambda f: (f.stops, f.price))
        logger.info(f"Total flights found: {len(all_flights)}")
        return all_flights

    def _fetch_offers_for_date(
        self,
        dep_iata: str,
        arr_iata: str,
        flight_date: date,
        adults: int,
        currency: str,
        token: str,
    ) -> list[Flight]:
        url = f"{self.base_url}/v2/shopping/flight-offers"
        headers = {"Authorization": f"Bearer {token}"}
        params = {
            "originLocationCode": dep_iata.upper(),
            "destinationLocationCode": arr_iata.upper(),
            "departureDate": flight_date.isoformat(),
            "adults": adults,
            "currencyCode": currency.upper(),
            "max": MAX_OFFERS_PER_DATE,
        }

        logger.debug(f"Amadeus request: {url} params={params}")

        try:
            response = self.session.get(
                url, headers=headers, params=params, timeout=REQUEST_TIMEOUT
            )
        except requests.RequestException as e:
            raise AviationEdgeError(f"Request failed: {e}")

        if response.status_code == 401:
            self._access_token = None
            raise AviationEdgeError("Amadeus token expired or invalid")
        elif response.status_code == 400:
            error_detail = ""
            try:
                err = response.json()
                errors = err.get("errors", [])
                if errors:
                    error_detail = errors[0].get("detail", response.text[:200])
            except Exception:
                error_detail = response.text[:200]
            raise AviationEdgeError(f"Bad request: {error_detail}")
        elif response.status_code != 200:
            raise AviationEdgeError(
                f"Amadeus API returned HTTP {response.status_code}: {response.text[:200]}"
            )

        data = response.json()
        offers = data.get("data", [])
        carriers = data.get("dictionaries", {}).get("carriers", {})

        return [self._normalize_offer(offer, carriers) for offer in offers]

    def _normalize_offer(self, offer: dict, carriers: dict) -> Flight:
        itinerary = offer.get("itineraries", [{}])[0]
        segments = itinerary.get("segments", [])
        price_info = offer.get("price", {})

        first_seg = segments[0] if segments else {}
        last_seg = segments[-1] if segments else {}

        dep = first_seg.get("departure", {})
        arr = last_seg.get("arrival", {})

        carrier_code = first_seg.get("carrierCode", "")
        airline_name = carriers.get(carrier_code, carrier_code)

        flight_numbers = [s.get("number", "") for s in segments]
        flight_number = flight_numbers[0] if flight_numbers else ""

        dep_dt = dep.get("at", "")
        arr_dt = arr.get("at", "")
        dep_date, dep_time = self._split_datetime(dep_dt)
        arr_date, arr_time = self._split_datetime(arr_dt)

        duration_str = itinerary.get("duration", "")
        duration_minutes = self._parse_iso_duration(duration_str)

        stops = len(segments) - 1

        price = float(price_info.get("grandTotal", 0) or price_info.get("total", 0) or 0)
        currency = price_info.get("currency", "EUR")

        cabin_class = "economy"
        try:
            traveler_pricings = offer.get("travelerPricings", [])
            if traveler_pricings:
                fare_details = traveler_pricings[0].get("fareDetailsBySegment", [])
                if fare_details:
                    cabin_class = fare_details[0].get("cabin", "ECONOMY").lower()
        except (IndexError, KeyError):
            pass

        return Flight(
            airline=airline_name,
            airline_code=carrier_code,
            flight_number=flight_number,
            origin=dep.get("iataCode", ""),
            destination=arr.get("iataCode", ""),
            departure_date=dep_date,
            departure_time=dep_time,
            arrival_date=arr_date,
            arrival_time=arr_time,
            duration_minutes=duration_minutes,
            stops=stops,
            price=price,
            currency=currency,
            cabin_class=cabin_class,
            booking_url=self._build_booking_url(
                dep.get("iataCode", ""),
                arr.get("iataCode", ""),
                dep_date,
            ),
            raw_data=offer,
        )

    def _build_booking_url(self, origin: str, destination: str, date_str: str) -> str:
        return (
            f"https://www.google.com/travel/flights"
            f"?q=flights+{origin}+to+{destination}+on+{date_str}"
        )

    def _split_datetime(self, datetime_str: str) -> tuple[str, str]:
        if not datetime_str:
            return "", ""
        if "T" in datetime_str:
            parts = datetime_str.split("T")
            return parts[0], parts[1][:5]
        return datetime_str[:10], ""

    def _parse_iso_duration(self, duration: str) -> int:
        """Parse ISO 8601 duration (e.g. 'PT2H10M') to minutes."""
        if not duration:
            return 0
        match = re.match(r"PT(?:(\d+)H)?(?:(\d+)M)?", duration)
        if not match:
            return 0
        hours = int(match.group(1) or 0)
        minutes = int(match.group(2) or 0)
        return hours * 60 + minutes


def create_aviation_edge_client(client_id: str, client_secret: str = "") -> AmadeusClient:
    """Factory function to create Amadeus flight search client."""
    return AmadeusClient(client_id, client_secret)
