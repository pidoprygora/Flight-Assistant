"""Ryanair API client for flight search (unofficial availability endpoint)."""

import logging
import re
from datetime import date, timedelta
from typing import Optional

import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

from models import Flight

logger = logging.getLogger(__name__)

RYANAIR_API_BASE = "https://www.ryanair.com/api/booking/v4"
REQUEST_TIMEOUT = 15
MAX_RETRIES = 2
BACKOFF_FACTOR = 0.3

RYANAIR_ALT_AIRPORTS: dict[str, list[str]] = {
    "FCO": ["CIA"],          # Rome: Fiumicino -> also try Ciampino
    "MXP": ["BGY"],          # Milan: Malpensa -> also try Bergamo
    "LHR": ["STN", "LTN"],   # London: Heathrow -> also try Stansted, Luton
    "LGW": ["STN", "LTN"],   # London: Gatwick -> also try Stansted, Luton
    "CDG": ["BVA"],          # Paris: CDG -> also try Beauvais
    "ORY": ["BVA"],          # Paris: Orly -> also try Beauvais
    "BRU": ["CRL"],          # Brussels -> also try Charleroi
    "FRA": ["HHN"],          # Frankfurt -> also try Hahn
    "DUS": ["NRN"],          # Dusseldorf -> also try Weeze
    "ARN": ["NYO"],          # Stockholm: Arlanda -> also try Skavsta
    "OSL": ["TRF"],          # Oslo: Gardermoen -> also try Torp
    "VCE": ["TSF"],          # Venice: Marco Polo -> also try Treviso
}


class RyanairError(Exception):
    """Error from Ryanair API."""
    pass


class RyanairClient:
    """Client for Ryanair's flight availability API."""

    def __init__(self, locale: str = "en-gb"):
        self.locale = locale
        self.base_url = f"{RYANAIR_API_BASE}/{self.locale}"
        self.session = self._create_session()

    def _create_session(self) -> requests.Session:
        session = requests.Session()
        retry_strategy = Retry(
            total=MAX_RETRIES,
            backoff_factor=BACKOFF_FACTOR,
            status_forcelist=[500, 502, 503, 504],
            allowed_methods=["GET"],
        )
        adapter = HTTPAdapter(max_retries=retry_strategy)
        session.mount("https://", adapter)
        session.headers.update({
            "User-Agent": (
                "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                "AppleWebKit/537.36 (KHTML, like Gecko) "
                "Chrome/131.0.0.0 Safari/537.36"
            ),
            "Accept": "application/json, text/plain, */*",
            "Accept-Language": "en-GB,en;q=0.9",
            "Accept-Encoding": "gzip, deflate",
            "Origin": "https://www.ryanair.com",
            "Referer": "https://www.ryanair.com/",
            "Connection": "keep-alive",
            "Sec-Fetch-Dest": "empty",
            "Sec-Fetch-Mode": "cors",
            "Sec-Fetch-Site": "same-origin",
        })
        return session

    def search_flights(
        self,
        dep_iata: str,
        arr_iata: str,
        date_from: date,
        date_to: date,
        adults: int = 1,
        currency: str = "EUR",
    ) -> list[Flight]:
        """Search for Ryanair flights across a date range.

        Automatically searches alternative airports that Ryanair uses
        (e.g. Rome CIA instead of FCO, Milan BGY instead of MXP).
        """
        dep_codes = [dep_iata.upper()] + RYANAIR_ALT_AIRPORTS.get(dep_iata.upper(), [])
        arr_codes = [arr_iata.upper()] + RYANAIR_ALT_AIRPORTS.get(arr_iata.upper(), [])

        logger.info(
            f"Searching Ryanair flights {dep_codes} -> {arr_codes} "
            f"from {date_from} to {date_to}"
        )

        all_flights: list[Flight] = []
        for dep in dep_codes:
            for arr in arr_codes:
                flights = self._search_route(dep, arr, date_from, date_to, adults, currency)
                all_flights.extend(flights)

        all_flights.sort(key=lambda f: f.price)
        logger.info(f"Ryanair total flights found: {len(all_flights)}")
        return all_flights

    def _search_route(
        self,
        dep_iata: str,
        arr_iata: str,
        date_from: date,
        date_to: date,
        adults: int,
        currency: str,
    ) -> list[Flight]:
        """Search a single origin-destination pair across a date range."""
        route_flights: list[Flight] = []
        current_date = date_from

        while current_date <= date_to:
            try:
                flights = self._fetch_availability(
                    dep_iata=dep_iata,
                    arr_iata=arr_iata,
                    flight_date=current_date,
                    adults=adults,
                    currency=currency,
                )
                route_flights.extend(flights)
                if flights:
                    logger.info(f"Ryanair {dep_iata}->{arr_iata}: {len(flights)} flights for {current_date}")
            except RyanairError as e:
                logger.warning(f"Ryanair {dep_iata}->{arr_iata}: failed for {current_date}: {e}")

            current_date += timedelta(days=1)

        return route_flights

    def _fetch_availability(
        self,
        dep_iata: str,
        arr_iata: str,
        flight_date: date,
        adults: int,
        currency: str,
    ) -> list[Flight]:
        url = f"{self.base_url}/availability"
        params = {
            "ADT": adults,
            "CHD": 0,
            "DateOut": flight_date.isoformat(),
            "Destination": arr_iata.upper(),
            "Disc": 0,
            "INF": 0,
            "Origin": dep_iata.upper(),
            "TEEN": 0,
            "promoCode": "",
            "IncludeConnectingFlights": "true",
            "FlexDaysBeforeOut": 0,
            "FlexDaysOut": 0,
            "FlexDaysBeforeIn": 0,
            "FlexDaysIn": 0,
            "RoundTrip": "false",
            "ToUs": "AGREED",
        }

        try:
            response = self.session.get(url, params=params, timeout=REQUEST_TIMEOUT)
        except requests.RequestException as e:
            raise RyanairError(f"Request failed: {e}")

        logger.info(
            f"Ryanair API response: HTTP {response.status_code}, "
            f"content-type={response.headers.get('content-type', 'unknown')}, "
            f"body_length={len(response.text)}"
        )

        if response.status_code == 403:
            raise RyanairError(
                "Ryanair blocked the request (HTTP 403). "
                "Likely IP-based filtering from cloud provider."
            )

        if response.status_code != 200:
            raise RyanairError(
                f"Ryanair API HTTP {response.status_code}: {response.text[:300]}"
            )

        content_type = response.headers.get("content-type", "")
        if "text/html" in content_type:
            raise RyanairError(
                "Ryanair returned HTML instead of JSON — likely a CAPTCHA or block page"
            )

        try:
            data = response.json()
        except ValueError:
            raise RyanairError(
                f"Invalid JSON from Ryanair. Body preview: {response.text[:200]}"
            )

        trips = data.get("trips", [])
        total_flight_entries = sum(
            len(fl)
            for t in trips
            for d in t.get("dates", [])
            for fl in [d.get("flights", [])]
        )
        logger.info(
            f"Ryanair parsed: {len(trips)} trips, "
            f"{total_flight_entries} flight entries, "
            f"currency={data.get('currency', '?')}"
        )

        currency_code = data.get("currency", currency)
        return self._parse_trips(data, currency_code)

    def _parse_trips(self, data: dict, currency: str) -> list[Flight]:
        flights: list[Flight] = []
        for trip in data.get("trips", []):
            origin = trip.get("origin", "")
            destination = trip.get("destination", "")
            for date_info in trip.get("dates", []):
                for flight_data in date_info.get("flights", []):
                    flight = self._normalize_flight(
                        flight_data, origin, destination, currency
                    )
                    if flight:
                        flights.append(flight)
        return flights

    def _normalize_flight(
        self, flight_data: dict, origin: str, destination: str, currency: str
    ) -> Optional[Flight]:
        regular_fare = flight_data.get("regularFare")
        if not regular_fare:
            return None

        fares = regular_fare.get("fares", [])
        price = sum(f.get("amount", 0) * f.get("count", 1) for f in fares)
        if price <= 0:
            return None

        segments = flight_data.get("segments", [])
        time_arr = flight_data.get("time", [])

        if len(time_arr) >= 2:
            dep_dt_str = time_arr[0]
            arr_dt_str = time_arr[1]
        elif segments:
            seg_times = segments[0].get("time", [])
            dep_dt_str = seg_times[0] if seg_times else ""
            arr_dt_str = seg_times[1] if len(seg_times) >= 2 else ""
        else:
            return None

        dep_date, dep_time = self._split_datetime(dep_dt_str)
        arr_date, arr_time = self._split_datetime(arr_dt_str)

        duration_str = flight_data.get("duration", "")
        duration_minutes = self._parse_duration(duration_str)

        flight_number_raw = flight_data.get("flightNumber", "")
        carrier_code, flight_number = self._parse_flight_number(flight_number_raw)

        operated_by = flight_data.get("operatedBy", "Ryanair")
        stops = max(0, len(segments) - 1)

        actual_origin = origin
        actual_destination = destination
        if segments:
            actual_origin = segments[0].get("origin", origin)
            actual_destination = segments[-1].get("destination", destination)

        return Flight(
            airline=operated_by or "Ryanair",
            airline_code=carrier_code or "FR",
            flight_number=flight_number,
            origin=actual_origin,
            destination=actual_destination,
            departure_date=dep_date,
            departure_time=dep_time,
            arrival_date=arr_date,
            arrival_time=arr_time,
            duration_minutes=duration_minutes,
            stops=stops,
            price=price,
            currency=currency,
            cabin_class="economy",
            booking_url=self._build_booking_url(
                actual_origin, actual_destination, dep_date
            ),
            raw_data=flight_data,
        )

    def _parse_flight_number(self, raw: str) -> tuple[str, str]:
        if not raw:
            return "FR", ""
        parts = raw.strip().split()
        if len(parts) >= 2:
            return parts[0], " ".join(parts[1:])
        return "FR", raw

    def _split_datetime(self, dt_str: str) -> tuple[str, str]:
        if not dt_str:
            return "", ""
        if "T" in dt_str:
            parts = dt_str.split("T")
            return parts[0], parts[1][:5]
        return dt_str[:10], ""

    def _parse_duration(self, duration_str: str) -> int:
        """Parse duration in 'HH:MM' or ISO 8601 'PT3H5M' format to minutes."""
        if not duration_str:
            return 0
        match = re.match(r"(\d{1,2}):(\d{2})", duration_str)
        if match:
            return int(match.group(1)) * 60 + int(match.group(2))
        match = re.match(r"PT(?:(\d+)H)?(?:(\d+)M)?", duration_str)
        if match:
            return int(match.group(1) or 0) * 60 + int(match.group(2) or 0)
        return 0

    def _build_booking_url(
        self, origin: str, destination: str, date_str: str
    ) -> str:
        return (
            f"https://www.ryanair.com/gb/en/trip/flights/select"
            f"?adults=1&teens=0&children=0&infants=0"
            f"&dateOut={date_str}&isReturn=false"
            f"&originIata={origin}&destinationIata={destination}"
        )


def create_ryanair_client() -> RyanairClient:
    """Factory function to create Ryanair client."""
    return RyanairClient()
