import pytest

from citypulse import api_handlers
from tests.fakes import make_services, principal_headers


def upload_one_clip(services, city="belfast", title="City Hall at dusk", lat=None, lon=None):
    services.blob_valet.existing_blobs.add("abc123.mp4")
    request_body = {"title": title, "city": city, "videoBlob": "abc123.mp4", "thumbBlob": "abc123.jpg"}
    if lat is not None:
        request_body.update({"lat": lat, "lon": lon})
    return api_handlers.handle_create_clip(principal_headers(), request_body, services)


def test_upload_url_needs_sign_in():
    result = api_handlers.handle_upload_url({}, {"fileName": "clip.mp4"}, make_services())
    assert result.status_code == 401


def test_upload_url_rejects_other_file_types():
    result = api_handlers.handle_upload_url(principal_headers(), {"fileName": "notes.exe"}, make_services())
    assert result.status_code == 400


def test_upload_url_returns_both_links():
    result = api_handlers.handle_upload_url(principal_headers(), {"fileName": "Holiday Clip.MP4"}, make_services())
    assert result.status_code == 200
    assert result.body["videoBlob"].endswith(".mp4")
    assert result.body["thumbBlob"] == result.body["clipId"] + ".jpg"


@pytest.mark.parametrize(
    "bad_body, expected_word",
    [
        ({"title": "", "city": "belfast", "videoBlob": "a.mp4", "thumbBlob": "a.jpg"}, "title"),
        ({"title": "ok", "city": "atlantis", "videoBlob": "a.mp4", "thumbBlob": "a.jpg"}, "city"),
        ({"title": "ok", "city": "belfast", "videoBlob": "../a.mp4", "thumbBlob": "a.jpg"}, "videoBlob"),
        ({"title": "ok", "city": "belfast", "videoBlob": "a.mp4", "thumbBlob": "a.jpg", "lat": 200, "lon": 0}, "range"),
    ],
)
def test_clip_metadata_validation(bad_body, expected_word):
    clean_values, validation_message = api_handlers.validate_new_clip(bad_body)
    assert clean_values is None
    assert expected_word in validation_message


def test_create_clip_stores_geojson_point_and_translations():
    services = make_services()
    result = upload_one_clip(services)
    assert result.status_code == 201
    stored_clip = services.cosmos_gateway.read_clip("belfast", "abc123")
    # GeoJSON is longitude first
    assert stored_clip["location"] == {"type": "Point", "coordinates": [-5.9301, 54.5973]}
    assert stored_clip["titleTranslations"]["fr"].startswith("fr:")
    assert stored_clip["tags"] == ["city", "street"]
    assert stored_clip["visible"] is True


def test_unsafe_thumbnail_hides_clip():
    services = make_services(severities={"Violence": 6, "Hate": 0})
    result = upload_one_clip(services)
    assert result.body["visible"] is False
    assert api_handlers.handle_feed(services).body["clips"] == []


def test_create_clip_needs_uploaded_blob():
    services = make_services()
    request_body = {"title": "x", "city": "paris", "videoBlob": "missing.mp4", "thumbBlob": "missing.jpg"}
    assert api_handlers.handle_create_clip(principal_headers(), request_body, services).status_code == 400


def test_feed_adds_fresh_media_links():
    services = make_services()
    upload_one_clip(services)
    feed_clips = api_handlers.handle_feed(services).body["clips"]
    assert feed_clips[0]["videoUrl"].startswith("https://fake/videos/abc123.mp4")
    assert "thumbUrl" in feed_clips[0]


def test_like_counts_once_per_user():
    services = make_services()
    upload_one_clip(services)
    first_like = api_handlers.handle_like(principal_headers(), "belfast", "abc123", services)
    second_like = api_handlers.handle_like(principal_headers(), "belfast", "abc123", services)
    assert first_like.body["likeCount"] == 1
    assert second_like.body["alreadyLiked"] is True
    assert services.cosmos_gateway.read_clip("belfast", "abc123")["likeCount"] == 1


def test_comment_is_stored_and_counted():
    services = make_services()
    upload_one_clip(services)
    result = api_handlers.handle_add_comment(principal_headers(), {"text": "Lovely light"}, "belfast", "abc123", services)
    assert result.status_code == 201
    assert result.body["authorName"] == "Test Traveller"
    assert services.cosmos_gateway.read_clip("belfast", "abc123")["commentCount"] == 1
    assert len(api_handlers.handle_list_comments("abc123", services).body["comments"]) == 1


def test_comment_needs_text():
    services = make_services()
    upload_one_clip(services)
    assert api_handlers.handle_add_comment(principal_headers(), {"text": "  "}, "belfast", "abc123", services).status_code == 400


def test_near_sorts_by_distance_in_every_mode():
    services = make_services()
    upload_one_clip(services, city="belfast")
    services.blob_valet.existing_blobs.add("def456.mp4")
    api_handlers.handle_create_clip(
        principal_headers(), {"title": "Canals", "city": "amsterdam", "videoBlob": "def456.mp4", "thumbBlob": "def456.jpg"}, services
    )
    # standing in Dublin, Belfast is closer than Amsterdam
    for query_mode in ("spatial", "filter", "scan"):
        result = api_handlers.handle_near({"lat": "53.3498", "lon": "-6.2603", "mode": query_mode}, services)
        assert [clip["city"] for clip in result.body["clips"]] == ["belfast", "amsterdam"]
        assert result.headers["x-citypulse-mode"] == query_mode
        assert 140 < result.body["clips"][0]["distanceKm"] < 150


def test_near_rejects_bad_coordinates():
    assert api_handlers.handle_near({"lat": "abc", "lon": "1"}, make_services()).status_code == 400


def test_trending_unknown_city():
    assert api_handlers.handle_trending({"city": "gotham"}, make_services()).status_code == 400


def test_me_reports_anonymous_and_signed_in():
    assert api_handlers.handle_me({}).body == {"signedIn": False}
    signed_in_body = api_handlers.handle_me(principal_headers(display_name="irfan@example.com")).body
    assert signed_in_body["name"] == "irfan"
    assert signed_in_body["provider"] == "google"
