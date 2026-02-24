"""Wizz Air API client for flight search (unofficial timetable endpoint)."""

import logging
import math
import re
from datetime import date, timedelta
from typing import Optional

import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

from models import Flight

logger = logging.getLogger(__name__)

WIZZAIR_BUILDNUMBER_URL = "https://wizzair.com/buildnumber"
EXCHANGE_RATE_URL = "https://open.er-api.com/v6/latest/EUR"
REQUEST_TIMEOUT = 15
MAX_RETRIES = 1
BACKOFF_FACTOR = 0.3
MAX_TIMETABLE_DAYS = 42

AVG_CRUISE_SPEED_KMH = 780
TAXI_CLIMB_DESCENT_MINUTES = 30

WIZZAIR_STATION_MAP: dict[str, str] = {
    "KIV": "RMO",
    "ODS": "OZH",
    "IEV": "IEV",
    "LWO": "LWO",
}

WIZZAIR_IATA_MAP: dict[str, str] = {
    "RMO": "KIV",
    "IAS": "KIV",
    "OZH": "ODS",
}


class WizzairError(Exception):
    """Error from Wizz Air API."""
    pass


def _haversine_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """Great-circle distance between two points in kilometres."""
    R = 6371
    dlat = math.radians(lat2 - lat1)
    dlon = math.radians(lon2 - lon1)
    a = (
        math.sin(dlat / 2) ** 2
        + math.cos(math.radians(lat1))
        * math.cos(math.radians(lat2))
        * math.sin(dlon / 2) ** 2
    )
    return R * 2 * math.atan2(math.sqrt(a), math.sqrt(1 - a))


def _estimate_flight_minutes(dist_km: float) -> int:
    return int(dist_km / AVG_CRUISE_SPEED_KMH * 60 + TAXI_CLIMB_DESCENT_MINUTES)


def _add_minutes_to_time(time_hhmm: str, minutes: int) -> str:
    """Return HH:MM after adding *minutes* to *time_hhmm* ('HH:MM')."""
    if not time_hhmm or ":" not in time_hhmm:
        return ""
    h, m = map(int, time_hhmm.split(":"))
    total = h * 60 + m + minutes
    return f"{(total // 60) % 24:02d}:{total % 60:02d}"


class WizzairClient:
    """Client for Wizz Air's timetable API."""

    def __init__(self):
        self.session = self._create_session()
        self._api_base: Optional[str] = None
        self._airport_coords: Optional[dict[str, tuple[float, float]]] = None
        self._exchange_rates: Optional[dict[str, float]] = None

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
        session.headers.update({
            "User-Agent": (
                "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                "AppleWebKit/537.36 (KHTML, like Gecko) "
                "Chrome/131.0.0.0 Safari/537.36"
            ),
            "Accept": "application/json, text/plain, */*",
            "Accept-Encoding": "gzip, deflate",
            "Accept-Language": "en-GB,en;q=0.9",
            "Content-Type": "application/json;charset=UTF-8",
            "Origin": "https://wizzair.com",
            "Referer": "https://wizzair.com/",
        })
        return session

    def _get_api_base(self) -> str:
        """Discover current API base URL from buildnumber endpoint."""
        if self._api_base:
            return self._api_base

        try:
            resp = self.session.get(WIZZAIR_BUILDNUMBER_URL, timeout=5)
            if resp.status_code == 200:
                # Response format: "SSR https://be.wizzair.com/27.45.0"
                text = resp.text.strip()
                match = re.search(r"(https://be\.wizzair\.com/[\d.]+)", text)
                if match:
                    self._api_base = match.group(1).rstrip("/")
                    logger.info(f"Wizz Air API base: {self._api_base}")
                    return self._api_base
        except requests.RequestException as e:
            logger.warning(f"Wizz Air: failed to discover API version: {e}")

        self._api_base = "https://be.wizzair.com/27.45.0"
        logger.info(f"Wizz Air: using fallback API base: {self._api_base}")
        return self._api_base

    def _load_airport_coords(self) -> dict[str, tuple[float, float]]:
        """Fetch airport coordinates from the Wizz Air map endpoint (cached)."""
        if self._airport_coords is not None:
            return self._airport_coords
        try:
            api_base = self._get_api_base()
            resp = self.session.get(
                f"{api_base}/Api/asset/map?languageCode=en-gb", timeout=8
            )
            if resp.status_code == 200:
                cities = resp.json().get("cities", [])
                self._airport_coords = {
                    c["iata"]: (c["latitude"], c["longitude"]) for c in cities
                }
                logger.info(f"Loaded coords for {len(self._airport_coords)} airports")
                return self._airport_coords
        except Exception as e:
            logger.warning(f"Failed to load airport coords: {e}")
        self._airport_coords = {}
        return self._airport_coords

    def _load_exchange_rates(self) -> dict[str, float]:
        """Fetch EUR-based exchange rates (cached)."""
        if self._exchange_rates is not None:
            return self._exchange_rates
        try:
            resp = requests.get(EXCHANGE_RATE_URL, timeout=5)
            if resp.status_code == 200:
                self._exchange_rates = resp.json().get("rates", {})
                logger.info("Loaded exchange rates")
                return self._exchange_rates
        except Exception as e:
            logger.warning(f"Failed to load exchange rates: {e}")
        self._exchange_rates = {}
        return self._exchange_rates

    def _convert_to_eur(self, amount: float, from_currency: str) -> Optional[float]:
        if from_currency == "EUR":
            return amount
        rates = self._load_exchange_rates()
        rate = rates.get(from_currency)
        if rate and rate > 0:
            return round(amount / rate, 2)
        return None

    def _estimate_duration(self, origin: str, destination: str) -> int:
        """Estimate flight duration in minutes from airport coordinates."""
        coords = self._load_airport_coords()
        orig = coords.get(origin)
        dest = coords.get(destination)
        if not orig or not dest:
            return 0
        dist = _haversine_km(orig[0], orig[1], dest[0], dest[1])
        return _estimate_flight_minutes(dist)

    def search_flights(
        self,
        dep_iata: str,
        arr_iata: str,
        date_from: date,
        date_to: date,
        adults: int = 1,
        currency: str = "EUR",
    ) -> list[Flight]:
        """Search for Wizz Air flights across a date range."""
        wizz_dep = WIZZAIR_STATION_MAP.get(dep_iata.upper(), dep_iata.upper())
        wizz_arr = WIZZAIR_STATION_MAP.get(arr_iata.upper(), arr_iata.upper())

        logger.info(
            f"Searching Wizz Air flights {dep_iata}({wizz_dep}) -> {arr_iata}({wizz_arr}) "
            f"from {date_from} to {date_to}"
        )

        api_base = self._get_api_base()
        url = f"{api_base}/Api/search/timetable"

        api_date_to = date_to
        if date_from >= date_to:
            api_date_to = date_from + timedelta(days=1)

        payload = {
            "flightList": [{
                "departureStation": wizz_dep,
                "arrivalStation": wizz_arr,
                "from": date_from.isoformat(),
                "to": api_date_to.isoformat(),
            }],
            "priceType": "regular",
            "adultCount": adults,
            "childCount": 0,
            "infantCount": 0,
        }

        try:
            response = self.session.post(url, json=payload, timeout=REQUEST_TIMEOUT)
        except requests.RequestException as e:
            raise WizzairError(f"Request failed: {e}")

        logger.info(
            f"Wizz Air API response: HTTP {response.status_code}, "
            f"body_length={len(response.text)}"
        )

        if response.status_code == 400:
            body = response.text[:300]
            if "InvalidMarket" in body or "InvalidProtocol" in body:
                logger.info(f"Wizz Air: route {dep_iata}->{arr_iata} not available")
                return []
            raise WizzairError(f"Bad request: {body}")

        if response.status_code == 429:
            raise WizzairError("Wizz Air rate limited (HTTP 429)")

        if response.status_code != 200:
            raise WizzairError(
                f"Wizz Air API HTTP {response.status_code}: {response.text[:200]}"
            )

        try:
            data = response.json()
        except ValueError:
            raise WizzairError("Invalid JSON from Wizz Air")

        flights = self._parse_timetable(data, dep_iata, arr_iata, adults)

        date_from_str = date_from.isoformat()
        date_to_str = date_to.isoformat()
        flights = [
            f for f in flights
            if date_from_str <= f.departure_date <= date_to_str
        ]

        flights.sort(key=lambda f: f.price)
        logger.info(f"Wizz Air total flights found: {len(flights)}")
        return flights

    def _parse_timetable(
        self, data: dict, req_origin: str, req_dest: str, adults: int
    ) -> list[Flight]:
        flights: list[Flight] = []

        est_duration: Optional[int] = None

        for flight_day in data.get("outboundFlights", []) or []:
            raw_origin = flight_day.get("departureStation", req_origin)
            raw_dest = flight_day.get("arrivalStation", req_dest)

            display_origin = WIZZAIR_IATA_MAP.get(raw_origin, raw_origin)
            display_dest = WIZZAIR_IATA_MAP.get(raw_dest, raw_dest)

            if est_duration is None:
                est_duration = self._estimate_duration(raw_origin, raw_dest)

            price_info = flight_day.get("price", {})
            price_per_person = price_info.get("amount", 0)
            orig_currency = price_info.get("currencyCode", "EUR")

            if not price_per_person or price_per_person <= 0:
                continue

            total_price = price_per_person * adults
            currency = orig_currency

            eur_price = self._convert_to_eur(total_price, orig_currency)
            if eur_price is not None:
                total_price = eur_price
                currency = "EUR"

            departure_times = flight_day.get("departureDates", [])
            if not departure_times:
                dep_date_str = flight_day.get("departureDate", "")
                if dep_date_str:
                    departure_times = [dep_date_str]

            for dep_dt in departure_times:
                dep_date, dep_time = self._split_datetime(dep_dt)
                if not dep_date:
                    continue

                arr_time = ""
                if dep_time and est_duration:
                    arr_time = _add_minutes_to_time(dep_time, est_duration)

                flights.append(Flight(
                    airline="Wizz Air",
                    airline_code="W6",
                    flight_number="",
                    origin=display_origin,
                    destination=display_dest,
                    departure_date=dep_date,
                    departure_time=dep_time,
                    arrival_date=dep_date,
                    arrival_time=f"~{arr_time}" if arr_time else "",
                    duration_minutes=est_duration or 0,
                    stops=0,
                    price=total_price,
                    currency=currency,
                    cabin_class="economy",
                    booking_url=self._build_booking_url(
                        raw_origin, raw_dest, dep_date, adults
                    ),
                ))

        return flights

    def _split_datetime(self, dt_str: str) -> tuple[str, str]:
        if not dt_str:
            return "", ""
        if "T" in dt_str:
            parts = dt_str.split("T")
            time_part = parts[1][:5]
            if time_part == "00:00":
                return parts[0], ""
            return parts[0], time_part
        return dt_str[:10], ""

    def _build_booking_url(
        self, origin: str, destination: str, date_str: str, adults: int = 1
    ) -> str:
        return (
            f"https://wizzair.com/en-gb/booking/select-flight/"
            f"{origin}/{destination}/{date_str}/null/{adults}/0/0/null"
        )


def create_wizzair_client() -> WizzairClient:
    """Factory function to create Wizz Air client."""
    return WizzairClient()
