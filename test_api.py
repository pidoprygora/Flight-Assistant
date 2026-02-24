"""Local test script to verify Amadeus API integration."""
import json
import sys
import time
import requests

LOG_PATH = r"c:\me\paralel programing\flight assistant\.cursor\debug.log"

def log(hypothesis_id, message, data=None):
    entry = {
        "id": f"log_{int(time.time()*1000)}",
        "timestamp": int(time.time() * 1000),
        "location": "test_api.py",
        "message": message,
        "data": data or {},
        "hypothesisId": hypothesis_id,
    }
    with open(LOG_PATH, "a", encoding="utf-8") as f:
        f.write(json.dumps(entry) + "\n")

def test_amadeus(client_id, client_secret):
    base = "https://test.api.amadeus.com"

    # Step 1: Get OAuth2 token
    log("AUTH", "Requesting OAuth2 token")
    token_resp = requests.post(
        f"{base}/v1/security/oauth2/token",
        data={
            "grant_type": "client_credentials",
            "client_id": client_id,
            "client_secret": client_secret,
        },
        timeout=20,
    )
    log("AUTH", "Token response", {
        "status": token_resp.status_code,
        "body": token_resp.text[:500],
    })

    if token_resp.status_code != 200:
        print(f"Auth failed: {token_resp.status_code}")
        print(token_resp.text[:500])
        return

    token = token_resp.json()["access_token"]
    log("AUTH", "Token obtained successfully")

    # Step 2: Search flights KRK -> FCO
    log("SEARCH", "Searching KRK -> FCO for 2026-06-24")
    search_resp = requests.get(
        f"{base}/v2/shopping/flight-offers",
        headers={"Authorization": f"Bearer {token}"},
        params={
            "originLocationCode": "KRK",
            "destinationLocationCode": "FCO",
            "departureDate": "2026-06-24",
            "adults": 1,
            "currencyCode": "EUR",
            "max": 5,
        },
        timeout=20,
    )
    log("SEARCH", "Search response", {
        "status": search_resp.status_code,
        "body": search_resp.text[:2000],
    })

    if search_resp.status_code == 200:
        data = search_resp.json()
        offers = data.get("data", [])
        carriers = data.get("dictionaries", {}).get("carriers", {})
        log("SEARCH", "Results summary", {
            "num_offers": len(offers),
            "carriers": carriers,
        })
        if offers:
            first = offers[0]
            log("SEARCH", "First offer details", {
                "price": first.get("price"),
                "itineraries": str(first.get("itineraries", []))[:500],
            })
            print(f"Found {len(offers)} flights!")
            print(f"Cheapest: {first['price']['grandTotal']} {first['price']['currency']}")
        else:
            print("No offers found for this route/date.")
    else:
        print(f"Search failed: {search_resp.status_code}")
        print(search_resp.text[:500])

    print("Done! Check .cursor/debug.log for full details.")

def test_ryanair():
    """Test Ryanair API directly."""
    sys.path.insert(0, "src")
    from ryanair import RyanairClient
    from datetime import date, timedelta

    print("\n=== RYANAIR API TEST ===")
    client = RyanairClient()

    search_date = date.today() + timedelta(days=21)
    origin, destination = "KRK", "BCN"

    print(f"Searching: {origin} -> {destination} on {search_date}")
    log("RYANAIR", f"Testing Ryanair {origin}->{destination} for {search_date}")

    try:
        flights = client.search_flights(
            dep_iata=origin,
            arr_iata=destination,
            date_from=search_date,
            date_to=search_date,
            adults=1,
            currency="EUR",
        )
        log("RYANAIR", f"Found {len(flights)} flights", {
            "flights": [f.to_dict() for f in flights],
        })
        if flights:
            print(f"Found {len(flights)} Ryanair flights!")
            for f in flights:
                print(
                    f"  {f.airline_code}{f.flight_number} | "
                    f"{f.origin}->{f.destination} | "
                    f"{f.departure_date} {f.departure_time}-{f.arrival_time} | "
                    f"{f.duration_minutes}min | "
                    f"{f.price:.2f} {f.currency} | "
                    f"stops={f.stops}"
                )
        else:
            print("No Ryanair flights found for this route/date.")
    except Exception as e:
        print(f"Ryanair test FAILED: {e}")
        log("RYANAIR", f"Error: {e}")
        import traceback
        traceback.print_exc()


if __name__ == "__main__":
    if len(sys.argv) >= 3:
        test_amadeus(sys.argv[1], sys.argv[2])
    elif len(sys.argv) >= 2 and sys.argv[1] == "ryanair":
        test_ryanair()
    else:
        print("Usage:")
        print("  python test_api.py <AMADEUS_CLIENT_ID> <AMADEUS_CLIENT_SECRET>")
        print("  python test_api.py ryanair")
        sys.exit(1)
