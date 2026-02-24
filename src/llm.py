"""LLM integration for parsing user queries into structured search parameters."""

import json
import logging
import re
from datetime import date, timedelta
from typing import Optional

import requests

from models import SearchParams

logger = logging.getLogger(__name__)

SYSTEM_PROMPT = """You are a flight search assistant. Parse user messages into structured flight search parameters.

You MUST determine the IATA airport code for EVERY city. You are an aviation expert. NEVER return null for airport codes.

CRITICAL — UKRAINE AIRPORTS ARE CLOSED:
All airports in Ukraine are closed due to the war. When a user mentions ANY Ukrainian city as origin or destination, you MUST substitute it with the nearest international airport in a neighboring country (NEVER Russia or Belarus):
- Kyiv, Zhytomyr, Chernihiv, Sumy, Poltava, Cherkasy, Vinnytsia → KRK (Krakow) or WAW (Warsaw) — use KRK as default
- Lviv, Ternopil, Ivano-Frankivsk, Lutsk, Rivne, Uzhhorod → KRK (Krakow)
- Odesa, Mykolaiv, Kherson → KIV (Chisinau, Moldova)
- Dnipro, Zaporizhzhia, Kharkiv, Donetsk, Luhansk → KRK (Krakow) or BUD (Budapest)
- Chernivtsi → KIV (Chisinau) or CLJ (Cluj-Napoca, Romania)
Set origin_text/destination_text to what the user wrote, but set the IATA code to the substitute airport.

AIRPORT CODES — you MUST always provide these, NEVER null:
- Krakow=KRK, Warsaw=WAW, Gdansk=GDN, Wroclaw=WRO, Katowice=KTW, Poznan=POZ, Rzeszow=RZE
- Rome=FCO, Milan=MXP, Venice=VCE, Naples=NAP, Bologna=BLQ, Pisa=PSA
- Barcelona=BCN, Madrid=MAD, Malaga=AGP, Valencia=VLC, Seville=SVQ, Alicante=ALC
- Paris=CDG, Lyon=LYS, Nice=NCE, Marseille=MRS, Toulouse=TLS
- London=LHR, Manchester=MAN, Edinburgh=EDI, Birmingham=BHX, Bristol=BRS
- Berlin=BER, Munich=MUC, Frankfurt=FRA, Hamburg=HAM, Dusseldorf=DUS, Cologne=CGN
- Amsterdam=AMS, Brussels=BRU, Eindhoven=EIN, Vienna=VIE, Zurich=ZRH, Geneva=GVA
- New York=JFK, Los Angeles=LAX, Chicago=ORD, Miami=MIA, San Francisco=SFO
- Istanbul=IST, Athens=ATH, Lisbon=LIS, Porto=OPO, Dublin=DUB, Larnaca=LCA
- Prague=PRG, Budapest=BUD, Bucharest=OTP, Sofia=SOF, Belgrade=BEG
- Chisinau=KIV, Tbilisi=TBS, Bratislava=BTS, Ljubljana=LJU, Zagreb=ZAG
- Bangkok=BKK, Tokyo=NRT, Dubai=DXB, Tel Aviv=TLV, Cairo=CAI, Antalya=AYT
- Tenerife=TFS, Palma de Mallorca=PMI, Lanzarote=ACE, Gran Canaria=LPA
For any city not listed, use your knowledge. You know all IATA codes worldwide.

DESTINATION SUGGESTIONS — VERY IMPORTANT:
When the user's destination is VAGUE or BROAD (region, country, concept like "somewhere warm", "beach", "Europe", "Italy", "east of Europe"), AND you CAN determine the origin and dates, DO NOT ask for clarification. Instead:
- Set "suggestions" to true
- Set "suggestion_message" to a short helpful intro in the SAME language the user wrote in
- Set "suggested_destinations" to a list of 4-6 specific airports that match the user's intent
- Still fill in origin_code, date_from, date_to, adults as best you can
- Set destination_code to null

Pick destinations that:
- Are popular and have good flight connections from the origin airport
- Match the user's intent (warm/beach/cultural/cheap etc.)
- Are diverse (different countries/cities when possible)
- Prefer airports served by low-cost carriers (Ryanair, Wizz Air) from the origin

Examples of vague destinations that should trigger suggestions:
- "somewhere warm" → suggest Malaga, Antalya, Athens, Tenerife, etc.
- "Italy" → suggest Rome FCO, Milan MXP, Naples NAP, Venice VCE, etc.
- "east of Europe" → suggest Prague, Budapest, Bucharest, Sofia, etc.
- "beach holiday" → suggest Barcelona, Larnaca, Palma, Antalya, etc.

When the user's origin is ALSO missing or vague, set need_clarification=true and ask for the departure city. Do NOT suggest destinations without knowing the origin.

RULES:
1. NEVER set origin_code to null. Always provide an IATA code for the origin.
2. Only set need_clarification=true if origin city is genuinely unrecognizable or missing.
3. For dates:
   - If no year is given, assume the current year.
   - If the resulting date is in the past, assume next year.
   - Support ranges like "24-26 June" meaning from June 24 to June 26.
   - If no specific dates given, suggest a week starting from 2 weeks from today.
4. If the date range exceeds 7 days, set need_clarification to true.
5. Default values: adults=1, cabin_class="economy", currency="EUR", locale="en"
6. Understand queries in ANY language (Ukrainian, Polish, English, etc.).
7. AIRLINE FILTER: If the user specifies a preferred airline (e.g., "by Ryanair", "Wizz Air flights", "only Lufthansa"), set airline_filter to the IATA airline code. Common codes:
   - Ryanair = FR (includes Malta Air which also uses FR)
   - Wizz Air = W6
   - Lufthansa = LH
   - Turkish Airlines = TK
   - LOT Polish = LO
   - British Airways = BA
   - easyJet = U2
   - Vueling = VY
   - KLM = KL
   - Air France = AF
   - Austrian = OS
   - SWISS = LX
   - Aegean = A3
   - TAP Portugal = TP
   - Norwegian = DY
   - Eurowings = EW
   - Pegasus = PC
   - SunExpress = XQ
   - Transavia = HV
   For any other airline, use your knowledge of IATA airline codes.
   If no airline is specified, set airline_filter to null.

RESPOND WITH ONLY VALID JSON in this exact schema:
{{
  "origin_text": "city/airport name as written by user",
  "destination_text": "city/airport name as written by user",
  "origin_code": "IATA code or null",
  "destination_code": "IATA code or null",
  "date_from": "YYYY-MM-DD",
  "date_to": "YYYY-MM-DD",
  "adults": 1,
  "cabin_class": "economy",
  "currency": "EUR",
  "locale": "en",
  "need_clarification": false,
  "clarifying_question": null,
  "suggestions": false,
  "suggestion_message": null,
  "suggested_destinations": null,
  "airline_filter": null
}}

If clarification is needed, set need_clarification to true and provide a helpful clarifying_question.
If destination suggestions are appropriate, set suggestions to true, provide suggestion_message, and suggested_destinations as [{{"city": "Name", "code": "IATA"}}].
Today's date is: {today}
"""

REQUEST_TIMEOUT = 30


class LLMError(Exception):
    """Error during LLM processing."""
    pass


class LLMClient:
    """Client for LLM API (OpenAI-compatible)."""

    def __init__(self, api_key: str, base_url: str = "https://api.openai.com/v1"):
        self.api_key = api_key
        self.base_url = base_url.rstrip("/")
        self.model = "gpt-4o-mini"

    def parse_user_query(
        self, text: str, conversation_history: list[dict] | None = None
    ) -> SearchParams:
        """Parse user natural language query into structured SearchParams.

        *conversation_history* is an optional list of previous
        ``{"role": ..., "content": ...}`` messages that give the LLM context
        about prior exchanges in the same chat.
        """
        today = date.today()
        system_prompt = SYSTEM_PROMPT.format(today=today.isoformat())

        try:
            response = self._call_chat_completion(
                system_prompt, text, conversation_history
            )
            parsed_json = self._extract_json(response)
            validated = self._validate_and_fix_dates(parsed_json, today)
            return SearchParams.from_dict(validated)
        except json.JSONDecodeError as e:
            logger.error(f"Failed to parse LLM response as JSON: {e}")
            raise LLMError(f"Invalid JSON response from LLM: {e}")
        except KeyError as e:
            logger.error(f"Missing required field in LLM response: {e}")
            raise LLMError(f"Missing required field: {e}")
        except Exception as e:
            logger.error(f"LLM processing error: {e}")
            raise LLMError(f"Failed to process query: {e}")

    def _call_chat_completion(
        self,
        system_prompt: str,
        user_message: str,
        conversation_history: list[dict] | None = None,
    ) -> str:
        """Call the chat completion API."""
        url = f"{self.base_url}/chat/completions"
        headers = {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json",
        }

        messages = [{"role": "system", "content": system_prompt}]
        if conversation_history:
            messages.extend(conversation_history)
        messages.append({"role": "user", "content": user_message})

        payload = {
            "model": self.model,
            "messages": messages,
            "temperature": 0.1,
            "max_tokens": 500,
        }

        logger.debug(f"Calling LLM with message: {user_message[:100]}...")

        response = requests.post(
            url,
            headers=headers,
            json=payload,
            timeout=REQUEST_TIMEOUT,
        )

        if response.status_code != 200:
            logger.error(f"LLM API error: {response.status_code} - {response.text}")
            raise LLMError(f"LLM API returned status {response.status_code}")

        data = response.json()
        content = data["choices"][0]["message"]["content"]
        logger.debug(f"LLM response: {content[:200]}...")
        return content

    def _extract_json(self, response: str) -> dict:
        """Extract JSON from LLM response, handling markdown code blocks."""
        response = response.strip()
        
        json_match = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", response, re.DOTALL)
        if json_match:
            response = json_match.group(1)
        elif response.startswith("```"):
            lines = response.split("\n")
            response = "\n".join(lines[1:-1] if lines[-1] == "```" else lines[1:])
        
        return json.loads(response)

    def _validate_and_fix_dates(self, data: dict, today: date) -> dict:
        """Validate and fix dates in parsed data."""
        date_from = date.fromisoformat(data["date_from"])
        date_to = date.fromisoformat(data["date_to"])

        if date_from < today:
            date_from = date_from.replace(year=date_from.year + 1)
            data["date_from"] = date_from.isoformat()

        if date_to < today:
            date_to = date_to.replace(year=date_to.year + 1)
            data["date_to"] = date_to.isoformat()

        if date_to < date_from:
            date_to = date_from
            data["date_to"] = date_to.isoformat()

        date_range = (date_to - date_from).days
        if date_range > 7:
            data["need_clarification"] = True
            data["clarifying_question"] = (
                f"The date range ({date_range} days) exceeds 7 days. "
                "Please specify a shorter range (max 7 days) for better results."
            )

        if data.get("suggestions") and data.get("suggested_destinations"):
            pass
        elif not data.get("origin_code") or not data.get("destination_code"):
            if not data.get("need_clarification"):
                missing = []
                if not data.get("origin_code"):
                    missing.append(f"origin airport for '{data.get('origin_text', 'unknown')}'")
                if not data.get("destination_code"):
                    missing.append(f"destination airport for '{data.get('destination_text', 'unknown')}'")
                
                data["need_clarification"] = True
                data["clarifying_question"] = (
                    f"I couldn't identify the airport code for: {', '.join(missing)}. "
                    "Please provide the IATA airport codes (e.g., JFK, LAX, LHR)."
                )

        return data


def create_llm_client(api_key: str) -> LLMClient:
    """Factory function to create LLM client."""
    return LLMClient(api_key)
