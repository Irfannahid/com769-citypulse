"""Small built-in city table, so uploads need no geocoding service."""

from dataclasses import dataclass


@dataclass(frozen=True)
class CityEntry:
    """One city the uploader can pick from the dropdown."""

    slug: str
    display_name: str
    country: str
    latitude: float
    longitude: float


# coordinates are city centres, rounded to 4 places (about 10 m) which is plenty for a pin
CITY_TABLE = (
    CityEntry("belfast", "Belfast", "United Kingdom", 54.5973, -5.9301),
    CityEntry("london", "London", "United Kingdom", 51.5074, -0.1278),
    CityEntry("dublin", "Dublin", "Ireland", 53.3498, -6.2603),
    CityEntry("paris", "Paris", "France", 48.8566, 2.3522),
    CityEntry("amsterdam", "Amsterdam", "Netherlands", 52.3676, 4.9041),
    CityEntry("berlin", "Berlin", "Germany", 52.5200, 13.4050),
    CityEntry("zurich", "Zurich", "Switzerland", 47.3769, 8.5417),
    CityEntry("vienna", "Vienna", "Austria", 48.2082, 16.3738),
    CityEntry("warsaw", "Warsaw", "Poland", 52.2297, 21.0122),
    CityEntry("barcelona", "Barcelona", "Spain", 41.3874, 2.1686),
    CityEntry("rome", "Rome", "Italy", 41.9028, 12.4964),
    CityEntry("istanbul", "Istanbul", "Turkey", 41.0082, 28.9784),
    CityEntry("dubai", "Dubai", "United Arab Emirates", 25.2048, 55.2708),
    CityEntry("dhaka", "Dhaka", "Bangladesh", 23.8103, 90.4125),
    CityEntry("tokyo", "Tokyo", "Japan", 35.6762, 139.6503),
    CityEntry("new-york", "New York", "United States", 40.7128, -74.0060),
)

CITY_BY_SLUG = {city_entry.slug: city_entry for city_entry in CITY_TABLE}


def find_city(city_slug: str):
    """Returns the CityEntry for a slug, or None when the slug is unknown."""
    return CITY_BY_SLUG.get((city_slug or "").strip().lower())
