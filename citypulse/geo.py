"""GeoJSON and distance helpers for the near me feed."""

import math

EARTH_RADIUS_METRES = 6_371_000


def make_geojson_point(latitude: float, longitude: float) -> dict:
    """Builds the GeoJSON Point that Cosmos indexes.

    Args:
        latitude: degrees north, -90 to 90.
        longitude: degrees east, -180 to 180.

    Returns:
        A dict in GeoJSON order, which is longitude first.
    """
    if not -90 <= latitude <= 90 or not -180 <= longitude <= 180:
        raise ValueError("latitude or longitude out of range")
    return {"type": "Point", "coordinates": [round(longitude, 6), round(latitude, 6)]}


def haversine_distance_metres(first_latitude, first_longitude, second_latitude, second_longitude) -> float:
    """Great circle distance, used by the full scan path and for checking ST_DISTANCE."""
    first_lat_radians = math.radians(first_latitude)
    second_lat_radians = math.radians(second_latitude)
    latitude_delta = math.radians(second_latitude - first_latitude)
    longitude_delta = math.radians(second_longitude - first_longitude)
    haversine_term = (
        math.sin(latitude_delta / 2) ** 2
        + math.cos(first_lat_radians) * math.cos(second_lat_radians) * math.sin(longitude_delta / 2) ** 2
    )
    return 2 * EARTH_RADIUS_METRES * math.asin(math.sqrt(haversine_term))


def parse_coordinate_pair(raw_latitude, raw_longitude):
    """Turns query string values into floats, or raises ValueError with a short message."""
    try:
        latitude = float(raw_latitude)
        longitude = float(raw_longitude)
    except (TypeError, ValueError):
        raise ValueError("lat and lon must be numbers")
    # reuse the range check in make_geojson_point
    make_geojson_point(latitude, longitude)
    return latitude, longitude
