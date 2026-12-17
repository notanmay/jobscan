"""One spelling per place, so a job listed on two boards is recognised as the same job.

Boards write the same city as "Bengaluru", "Bangalore, IND" or "Bengaluru, Karnataka,
India". Only known cities are rewritten, and a state or country is only dropped when it
belongs to that city, so "Hyderabad, Sindh, Pakistan" stays apart from "Hyderabad".
Anything bigger than a city ("Mumbai Metropolitan Region", "Delhi / NCR", "Bangalore
Rural") is left alone, as is a city name shared by several places ("Salem", "Aurangabad").

job_id is built from this. Changing the tables changes ids, so tracker rows saved with the
old ones would need migrating (see tracker._load).
"""

from __future__ import annotations

import re
import unicodedata

_COUNTRY = {"india", "ind", "in"}

_STATE_CODES = {
    "ap": "andhra pradesh", "br": "bihar", "ch": "chandigarh", "ct": "chhattisgarh",
    "dl": "delhi", "ga": "goa", "gj": "gujarat", "hr": "haryana", "jh": "jharkhand",
    "ka": "karnataka", "kl": "kerala", "mh": "maharashtra", "mp": "madhya pradesh",
    "or": "odisha", "pb": "punjab", "rj": "rajasthan", "tg": "telangana",
    "tn": "tamil nadu", "ts": "telangana", "up": "uttar pradesh", "wb": "west bengal",
}

# city: (state, other names for the same city)
_CITIES = {
    "ahmedabad": ("gujarat", []),
    "amritsar": ("punjab", []),
    "bengaluru": ("karnataka", [
        "bangalore", "bengaluru urban", "bangalore urban", "bengaluru north", "bengaluru south",
        "bengaluru east", "bengaluru west"]),
    "bhopal": ("madhya pradesh", []),
    "bhubaneswar": ("odisha", []),
    "chandigarh": ("chandigarh", []),
    "chennai": ("tamil nadu", ["madras"]),
    "coimbatore": ("tamil nadu", []),
    "delhi": ("delhi", ["new delhi"]),
    "faridabad": ("haryana", []),
    "gandhinagar": ("gujarat", []),
    "ghaziabad": ("uttar pradesh", []),
    "greater noida": ("uttar pradesh", []),
    "gurugram": ("haryana", ["gurgaon"]),
    "hubballi": ("karnataka", ["hubli"]),
    "hyderabad": ("telangana", []),
    "indore": ("madhya pradesh", []),
    "jaipur": ("rajasthan", []),
    "kanpur": ("uttar pradesh", []),
    "kochi": ("kerala", ["cochin"]),
    "kolkata": ("west bengal", ["calcutta"]),
    "kozhikode": ("kerala", ["calicut"]),
    "lucknow": ("uttar pradesh", []),
    "ludhiana": ("punjab", []),
    "madurai": ("tamil nadu", []),
    "mangaluru": ("karnataka", ["mangalore"]),
    "mohali": ("punjab", ["sahibzada ajit singh nagar"]),
    "mumbai": ("maharashtra", ["bombay", "mumbai all areas"]),
    "mysuru": ("karnataka", ["mysore"]),
    "nagpur": ("maharashtra", []),
    "nashik": ("maharashtra", ["nasik"]),
    "navi mumbai": ("maharashtra", []),
    "noida": ("uttar pradesh", []),
    "pune": ("maharashtra", ["poona", "pune city"]),
    "surat": ("gujarat", []),
    "thane": ("maharashtra", []),
    "thiruvananthapuram": ("kerala", ["trivandrum"]),
    "vadodara": ("gujarat", ["baroda"]),
    "vijayawada": ("andhra pradesh", []),
    "visakhapatnam": ("andhra pradesh", ["vizag"]),
}
_CITY_NAMES = {name: city for city, (_, others) in _CITIES.items() for name in [city, *others]}


def _clean(part: str) -> str:
    """Lowercase words only, accents removed: "Karnātaka" -> "karnataka"."""
    text = unicodedata.normalize("NFKD", part)
    text = "".join(c for c in text if not unicodedata.combining(c)).lower()
    return " ".join(re.findall(r"[a-z0-9]+", text))


def canonical(location: str) -> str:
    """A key that is equal for two spellings of the same place (or list of places)."""
    parts = [p for p in map(_clean, re.split(r"[,;]", location or "")) if p]
    cities = {_CITY_NAMES[p] for p in parts if p in _CITY_NAMES}
    if not cities:
        if _COUNTRY & set(parts) - {"in"}:  # "Gary, IN" is Indiana
            parts = ["india" if p == "ind" else _STATE_CODES.get(p, p) for p in parts]
        return "".join(dict.fromkeys(parts))

    implied = _COUNTRY | {_CITIES[c][0] for c in cities}
    rest = [p for p in parts
            if p not in _CITY_NAMES and _STATE_CODES.get(p, p) not in implied]
    return "".join(sorted(cities) + list(dict.fromkeys(rest)))
