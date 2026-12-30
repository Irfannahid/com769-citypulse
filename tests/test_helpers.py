import base64
import json

import pytest

from citypulse.ai_services import is_unsafe
from citypulse.auth_principal import read_signed_in_user
from citypulse.blob_valet import build_blob_names
from citypulse.cities import CITY_TABLE, find_city
from citypulse.geo import haversine_distance_metres, make_geojson_point, parse_coordinate_pair


def test_geojson_point_is_longitude_first():
    assert make_geojson_point(51.5, -0.12) == {"type": "Point", "coordinates": [-0.12, 51.5]}


def test_geojson_point_rejects_out_of_range():
    with pytest.raises(ValueError):
        make_geojson_point(91, 0)


def test_haversine_london_to_paris():
    # roughly 344 km between the two centres
    distance_km = haversine_distance_metres(51.5074, -0.1278, 48.8566, 2.3522) / 1000
    assert 340 < distance_km < 348


def test_parse_coordinate_pair_message():
    with pytest.raises(ValueError, match="numbers"):
        parse_coordinate_pair("north", "1")


def test_city_table_slugs_are_unique_and_lookup_is_case_insensitive():
    assert len({city.slug for city in CITY_TABLE}) == len(CITY_TABLE)
    assert find_city(" Belfast ").display_name == "Belfast"
    assert find_city("nowhere") is None


def test_blob_names_keep_only_the_extension():
    assert build_blob_names("abc", "My Trip (1).MOV") == ("abc.mov", "abc.jpg")


def test_unsafe_threshold():
    assert is_unsafe({"Violence": 4}) is True
    assert is_unsafe({"Violence": 2, "Hate": 0}) is False


def test_principal_falls_back_to_header_name():
    principal = {"auth_typ": "google", "claims": []}
    request_headers = {
        "x-ms-client-principal": base64.b64encode(json.dumps(principal).encode()).decode(),
        "x-ms-client-principal-id": "u1",
        "x-ms-client-principal-name": "someone@gmail.com",
    }
    signed_in_user = read_signed_in_user(request_headers)
    assert signed_in_user.display_name == "someone"
    assert signed_in_user.identity_provider == "google"


def test_principal_garbage_is_anonymous():
    assert read_signed_in_user({"x-ms-client-principal": "%%%not-base64"}) is None


def test_github_principal_uses_login_claim():
    # github sends no name claim, only urn:github:login
    principal = {"auth_typ": "github", "claims": [{"typ": "urn:github:login", "val": "Irfannahid"}]}
    request_headers = {
        "x-ms-client-principal": base64.b64encode(json.dumps(principal).encode()).decode(),
        "x-ms-client-principal-id": "39634400",
        "x-ms-client-principal-name": "Irfannahid",
    }
    signed_in_user = read_signed_in_user(request_headers)
    assert signed_in_user.display_name == "Irfannahid"
    assert signed_in_user.identity_provider == "github"


def test_staging_prefix_reaches_cosmos_container_names():
    from citypulse.cosmos_store import CosmosGateway
    from citypulse.settings import CityPulseSettings
    import os
    os.environ["DATA_PREFIX"] = "stg-"
    try:
        assert CityPulseSettings.from_environment().data_prefix == "stg-"
    finally:
        del os.environ["DATA_PREFIX"]
    gateway = CosmosGateway("unused", "appdb", "stg-")
    assert gateway._container_prefix == "stg-"
