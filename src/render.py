"""Message rendering for Telegram."""

from typing import Optional

from models import Flight, SearchParams


def render_flight(flight: dict, index: int) -> str:
    """Render a single flight as HTML."""
    airline = flight.get("airline", "Unknown")
    airline_code = flight.get("airline_code", "")
    flight_number = flight.get("flight_number", "")
    
    origin = flight.get("origin", "")
    destination = flight.get("destination", "")
    
    dep_date = flight.get("departure_date", "")
    dep_time = flight.get("departure_time", "")
    arr_date = flight.get("arrival_date", "")
    arr_time = flight.get("arrival_time", "")
    
    duration = flight.get("duration_minutes", 0)
    hours = duration // 60
    minutes = duration % 60
    is_estimate = arr_time.startswith("~") if arr_time else False
    if duration > 0:
        duration_str = f"~{hours}h {minutes}m" if is_estimate else f"{hours}h {minutes}m"
    else:
        duration_str = "N/A"
    
    stops = flight.get("stops", 0)
    stops_str = "Direct" if stops == 0 else f"{stops} stop{'s' if stops > 1 else ''}"
    
    price = flight.get("price", 0)
    currency = flight.get("currency", "EUR")
    
    flight_id = f"{airline_code}{flight_number}" if airline_code and flight_number else ""

    booking_url = flight.get("booking_url")

    lines = [
        f"<b>{index}. {airline}</b>" + (f" ({flight_id})" if flight_id else ""),
        f"   ✈️ {origin} → {destination}",
        f"   📅 {dep_date} {dep_time}" + (f" - {arr_time}" if arr_time else ""),
        f"   ⏱ {duration_str} | {stops_str}",
        f"   💰 <b>{price:.2f} {currency}</b>",
    ]

    if booking_url:
        lines.append(f'   🔗 <a href="{booking_url}">Book ticket</a>')

    return "\n".join(lines)


def render_flights_page(
    flights: list[dict],
    page: int,
    total_pages: int,
    total_results: int,
    params: Optional[dict] = None,
) -> str:
    """Render a page of flight results as HTML message."""
    if not flights:
        return render_no_results(params)

    lines = []
    
    if params:
        origin = params.get("origin_code") or params.get("origin_text", "")
        destination = params.get("destination_code") or params.get("destination_text", "")
        date_from = params.get("date_from", "")
        date_to = params.get("date_to", "")
        
        header = f"🛫 <b>Flights: {origin} → {destination}</b>"
        if date_from == date_to:
            header += f"\n📅 {date_from}"
        else:
            header += f"\n📅 {date_from} to {date_to}"

        airline_filter = params.get("airline_filter")
        if airline_filter:
            header += f"\n🏷 Airline: <b>{airline_filter}</b>"

        lines.append(header)
        lines.append("")

    start_index = (page - 1) * 5 + 1
    for i, flight in enumerate(flights):
        lines.append(render_flight(flight, start_index + i))
        lines.append("")

    lines.append(f"<i>Showing {len(flights)} of {total_results} results</i>")
    
    return "\n".join(lines)


def render_no_results(params: Optional[dict] = None) -> str:
    """Render a 'no results' message."""
    message = "❌ <b>No flights found</b>\n\n"
    
    if params:
        origin = params.get("origin_code") or params.get("origin_text", "")
        destination = params.get("destination_code") or params.get("destination_text", "")
        date_from = params.get("date_from", "")
        date_to = params.get("date_to", "")
        
        message += f"Search: {origin} → {destination}\n"
        if date_from == date_to:
            message += f"Date: {date_from}\n"
        else:
            message += f"Dates: {date_from} to {date_to}\n"
    
    message += "\n<i>Try different dates or airports.</i>"
    return message


def render_suggestions(params: SearchParams) -> str:
    """Render destination suggestions message."""
    origin = params.origin_code or params.origin_text
    message = params.suggestion_message or "Here are some destinations for you:"

    date_str = params.date_from.isoformat()
    if params.date_from != params.date_to:
        date_str += f" to {params.date_to.isoformat()}"

    lines = [
        f"✈️ <b>{message}</b>",
        "",
        f"📍 From: <b>{origin}</b>",
        f"📅 {date_str}",
        f"👥 {params.adults} adult{'s' if params.adults > 1 else ''}",
        "",
        "<i>Choose a destination below:</i>",
    ]
    return "\n".join(lines)


def render_clarification(question: str, params: Optional[SearchParams] = None) -> str:
    """Render a clarification request."""
    message = "❓ <b>I need some clarification</b>\n\n"
    message += question
    
    if params:
        message += "\n\n<i>What I understood so far:</i>\n"
        if params.origin_text:
            message += f"• From: {params.origin_text}"
            if params.origin_code:
                message += f" ({params.origin_code})"
            message += "\n"
        if params.destination_text:
            message += f"• To: {params.destination_text}"
            if params.destination_code:
                message += f" ({params.destination_code})"
            message += "\n"
        if params.date_from:
            message += f"• Dates: {params.date_from.isoformat()}"
            if params.date_to and params.date_to != params.date_from:
                message += f" to {params.date_to.isoformat()}"
            message += "\n"
    
    return message


def render_searching(params: SearchParams) -> str:
    """Render a 'searching' status message."""
    origin = params.origin_code or params.origin_text
    destination = params.destination_code or params.destination_text
    
    message = f"🔍 <b>Searching flights...</b>\n\n"
    message += f"✈️ {origin} → {destination}\n"
    
    if params.date_from == params.date_to:
        message += f"📅 {params.date_from.isoformat()}\n"
    else:
        days = (params.date_to - params.date_from).days + 1
        message += f"📅 {params.date_from.isoformat()} to {params.date_to.isoformat()} ({days} days)\n"
    
    message += f"👥 {params.adults} adult{'s' if params.adults > 1 else ''}\n"
    message += f"💺 {params.cabin_class.value.title()}\n"

    if params.airline_filter:
        message += f"🏷 Airline: {params.airline_filter}\n"

    return message


def render_error(error_message: str = "An error occurred") -> str:
    """Render an error message."""
    return f"⚠️ <b>Error</b>\n\n{error_message}\n\n<i>Please try again later.</i>"


def render_welcome() -> str:
    """Render welcome message."""
    return """👋 <b>Welcome to Flight Assistant!</b>

I can help you search for flights. Just tell me:
• Where you want to fly from and to
• Your travel dates

<b>Example:</b>
<i>"all flights from Krakow to Rome for 24-26 June"</i>
<i>"flights NYC to London next Friday"</i>
<i>"cheap flights from Warsaw to Paris 15-17 March"</i>

Let me know what you're looking for! ✈️"""


def render_help() -> str:
    """Render help message."""
    return """ℹ️ <b>How to use Flight Assistant</b>

<b>Search for flights:</b>
Just type naturally! For example:
• <i>"flights from Berlin to Madrid 10-12 April"</i>
• <i>"all flights JFK to LHR for next week"</i>
• <i>"cheap flights from Prague to Barcelona June 5-7"</i>

<b>Tips:</b>
• I understand city names and airport codes
• You can specify date ranges (max 7 days)
• Results are sorted by price
• Use the Prev/Next buttons to navigate

<b>Commands:</b>
/start - Welcome message
/help - This help message"""
