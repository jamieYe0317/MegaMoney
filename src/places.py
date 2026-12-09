"""Where a US city is, for the map of purchases.

The bank gives a purchase a city at best, never a dependable street address, so
the map works by city. Coordinates come from a list kept in the app
(src/cities.txt, from the US Census Bureau), so no purchase is sent to a
geocoding service to be looked up.
"""

import re
from functools import lru_cache
from pathlib import Path

CITIES = Path(__file__).with_name("cities.txt")
SHORT = {"st": "saint", "ft": "fort", "mt": "mount", "n": "north", "s": "south", "e": "east", "w": "west"}
# Places a bank names that the Census lists under another name or not at all, and
# two whose middle is nowhere useful: San Francisco's is in the ocean (it owns
# islands far out) and New York's is in Brooklyn.
ALSO = {("san francisco", "CA"): (37.77, -122.42), ("new york", "NY"): (40.71, -74.01),
        ("new york city", "NY"): (40.71, -74.01), ("nyc", "NY"): (40.71, -74.01),
        ("manhattan", "NY"): (40.78, -73.97), ("brooklyn", "NY"): (40.65, -73.95),
        ("queens", "NY"): (40.73, -73.79), ("bronx", "NY"): (40.84, -73.87),
        ("staten island", "NY"): (40.58, -74.15), ("long island city", "NY"): (40.74, -73.95),
        ("astoria", "NY"): (40.76, -73.92), ("flushing", "NY"): (40.77, -73.82),
        ("jamaica", "NY"): (40.69, -73.81), ("nashville", "TN"): (36.16, -86.78),
        ("louisville", "KY"): (38.25, -85.76), ("lexington", "KY"): (38.04, -84.50),
        ("augusta", "GA"): (33.47, -81.97), ("athens", "GA"): (33.96, -83.38),
        ("macon", "GA"): (32.84, -83.63), ("honolulu", "HI"): (21.31, -157.86),
        ("boise", "ID"): (43.62, -116.20), ("ventura", "CA"): (34.28, -119.29),
        ("hollywood", "CA"): (34.10, -118.33)}


def _key(city: str) -> str:
    words = re.sub(r"[^a-z0-9 ]", "", city.lower().replace("-", " ")).split()
    return " ".join(SHORT.get(word, word) for word in words)


@lru_cache(maxsize=1)
def _known() -> dict:
    known = {}
    for line in CITIES.read_text(encoding="utf-8").splitlines():
        if line and not line.startswith("#"):
            state, city, lat, lon = line.split("|")
            known[_key(city), state] = (float(lat), float(lon))
    return {**known, **ALSO}


def find(city: str, state: str) -> tuple[float, float] | None:
    """(latitude, longitude) of a US city, or None when it is not on the list."""
    return _known().get((_key(city or ""), (state or "").strip().upper()))
