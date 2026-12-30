"""Request handling logic, kept apart from azure.functions so pytest can call it with fakes.

Every handler returns an ApiResult and never raises for bad input.
"""

import logging
import time
from dataclasses import dataclass, field

from citypulse.ai_services import is_unsafe
from citypulse.auth_principal import read_signed_in_user
from citypulse.cities import CITY_TABLE, find_city
from citypulse.geo import haversine_distance_metres, make_geojson_point, parse_coordinate_pair
from citypulse.models import ClipRecord, CommentRecord, LikeRecord, new_clip_id
from citypulse.trending_projector import rank_clips_for_trending

logger = logging.getLogger(__name__)

MAX_TITLE_LENGTH = 90
MAX_COMMENT_LENGTH = 280
DEFAULT_NEAR_RADIUS_METRES = 3_000_000
FEED_PAGE_SIZE = 20


@dataclass
class ApiResult:
    status_code: int
    body: dict
    headers: dict = field(default_factory=dict)


def error_result(status_code: int, message: str) -> ApiResult:
    return ApiResult(status_code, {"error": message})


def attach_media_links(clip_summaries, blob_valet) -> list:
    """Adds fresh SAS links per request. Links are never cached with the data."""
    for clip_summary in clip_summaries:
        if clip_summary.get("videoBlob"):
            clip_summary["videoUrl"] = blob_valet.playback_url(clip_summary["videoBlob"])
        if clip_summary.get("thumbBlob"):
            clip_summary["thumbUrl"] = blob_valet.thumb_url(clip_summary["thumbBlob"])
    return clip_summaries


def ru_headers(cosmos_gateway, started_at) -> dict:
    # exposed so the load test and the video can show RU and server time per call
    return {
        "x-citypulse-ru": str(cosmos_gateway.last_request_charge),
        "x-citypulse-ms": str(round((time.perf_counter() - started_at) * 1000, 1)),
    }


def handle_list_cities() -> ApiResult:
    city_rows = [
        {"slug": city.slug, "name": city.display_name, "country": city.country, "lat": city.latitude, "lon": city.longitude}
        for city in CITY_TABLE
    ]
    return ApiResult(200, {"cities": city_rows}, {"Cache-Control": "public, max-age=3600"})


def handle_me(request_headers) -> ApiResult:
    signed_in_user = read_signed_in_user(request_headers)
    if signed_in_user is None:
        return ApiResult(200, {"signedIn": False})
    return ApiResult(
        200,
        {"signedIn": True, "userId": signed_in_user.user_id, "name": signed_in_user.display_name,
         "provider": signed_in_user.identity_provider},
    )


def handle_upload_url(request_headers, request_body, services) -> ApiResult:
    signed_in_user = read_signed_in_user(request_headers)
    if signed_in_user is None:
        return error_result(401, "sign in to upload")
    try:
        upload_link_set = services.blob_valet.create_upload_links(new_clip_id(), (request_body or {}).get("fileName", ""))
    except ValueError as naming_error:
        return error_result(400, str(naming_error))
    clip_id = upload_link_set.video_blob_name.rsplit(".", 1)[0]
    return ApiResult(
        200,
        {
            "clipId": clip_id,
            "videoBlob": upload_link_set.video_blob_name,
            "thumbBlob": upload_link_set.thumb_blob_name,
            "videoUploadUrl": upload_link_set.video_upload_url,
            "thumbUploadUrl": upload_link_set.thumb_upload_url,
            "expiresAt": upload_link_set.expires_at,
        },
    )


def validate_new_clip(request_body):
    """Checks the metadata POST and returns (clean values, None) or (None, error message)."""
    request_body = request_body or {}
    clip_title = str(request_body.get("title", "")).strip()
    if not clip_title or len(clip_title) > MAX_TITLE_LENGTH:
        return None, f"title is required and must be at most {MAX_TITLE_LENGTH} characters"
    city_entry = find_city(request_body.get("city", ""))
    if city_entry is None:
        return None, "city must be one of /api/cities"
    video_blob_name = str(request_body.get("videoBlob", ""))
    thumb_blob_name = str(request_body.get("thumbBlob", ""))
    if not video_blob_name or not thumb_blob_name or "/" in video_blob_name or "/" in thumb_blob_name:
        return None, "videoBlob and thumbBlob from /api/upload-url are required"
    # own coordinates are optional (browser geolocation), otherwise the city centre is used
    if request_body.get("lat") is not None and request_body.get("lon") is not None:
        try:
            pin_latitude, pin_longitude = parse_coordinate_pair(request_body["lat"], request_body["lon"])
        except ValueError as coordinate_error:
            return None, str(coordinate_error)
    else:
        pin_latitude, pin_longitude = city_entry.latitude, city_entry.longitude
    return {
        "title": clip_title,
        "city_entry": city_entry,
        "video_blob_name": video_blob_name,
        "thumb_blob_name": thumb_blob_name,
        "latitude": pin_latitude,
        "longitude": pin_longitude,
        "credit": str(request_body.get("credit", "")).strip()[:120],
    }, None


def handle_create_clip(request_headers, request_body, services) -> ApiResult:
    """Write side of CQRS: stores the clip, the change feed does the rest."""
    signed_in_user = read_signed_in_user(request_headers)
    if signed_in_user is None:
        return error_result(401, "sign in to upload")
    clean_values, validation_message = validate_new_clip(request_body)
    if validation_message:
        return error_result(400, validation_message)
    if not services.blob_valet.video_exists(clean_values["video_blob_name"]):
        return error_result(400, "video blob not found, upload it first")

    started_at = time.perf_counter()
    thumbnail_bytes = b""
    try:
        thumbnail_bytes = services.blob_valet.read_thumbnail_bytes(clean_values["thumb_blob_name"])
    except Exception as thumbnail_error:  # missing thumbnail should not block the upload
        logger.warning("thumbnail not readable: %s", thumbnail_error)
    safety_outcome = services.thumbnail_inspector.check_safety(thumbnail_bytes)
    vision_tags = services.thumbnail_inspector.suggest_tags(thumbnail_bytes)
    title_translations = services.title_translator.translate(clean_values["title"])
    hidden_by_moderation = is_unsafe(safety_outcome["severities"])

    city_entry = clean_values["city_entry"]
    clip_record = ClipRecord(
        id=clean_values["video_blob_name"].rsplit(".", 1)[0],
        city=city_entry.slug,
        city_name=city_entry.display_name,
        title=clean_values["title"],
        location=make_geojson_point(clean_values["latitude"], clean_values["longitude"]),
        video_blob_name=clean_values["video_blob_name"],
        thumb_blob_name=clean_values["thumb_blob_name"],
        creator_id=signed_in_user.user_id,
        creator_name=signed_in_user.display_name,
        credit=clean_values["credit"],
        title_translations=title_translations,
        vision_tags=vision_tags,
        moderation={"checked": safety_outcome["checked"], "severities": safety_outcome["severities"]},
        visible=not hidden_by_moderation,
    )
    services.cosmos_gateway.create_clip(clip_record.to_cosmos_document())
    logger.info("clip %s saved in %s, hidden=%s", clip_record.id, clip_record.city, hidden_by_moderation)
    return ApiResult(
        201,
        {"id": clip_record.id, "city": clip_record.city, "visible": clip_record.visible, "tags": vision_tags,
         "titleTranslations": title_translations},
        ru_headers(services.cosmos_gateway, started_at),
    )


def handle_feed(services) -> ApiResult:
    started_at = time.perf_counter()
    latest_clips = services.cosmos_gateway.list_latest_clips(FEED_PAGE_SIZE)
    return ApiResult(200, {"clips": attach_media_links(latest_clips, services.blob_valet)},
                     ru_headers(services.cosmos_gateway, started_at))


def handle_near(query_parameters, services) -> ApiResult:
    """Near me feed. mode=filter and mode=scan are the older paths, kept only for the comparison."""
    try:
        here_latitude, here_longitude = parse_coordinate_pair(query_parameters.get("lat"), query_parameters.get("lon"))
        radius_metres = int(query_parameters.get("radius", DEFAULT_NEAR_RADIUS_METRES))
    except ValueError as parameter_error:
        return error_result(400, str(parameter_error))
    started_at = time.perf_counter()
    if query_parameters.get("mode") == "scan":
        all_visible_clips = services.cosmos_gateway.list_all_visible_clips()
        nearby_clip_results = []
        for clip_summary in all_visible_clips:
            clip_longitude, clip_latitude = clip_summary["location"]["coordinates"]
            clip_summary["distanceMetres"] = haversine_distance_metres(here_latitude, here_longitude, clip_latitude, clip_longitude)
            if clip_summary["distanceMetres"] < radius_metres:
                nearby_clip_results.append(clip_summary)
        nearby_clip_results.sort(key=lambda clip_summary: clip_summary["distanceMetres"])
        nearby_clip_results = nearby_clip_results[:FEED_PAGE_SIZE]
        query_mode = "scan"
    elif query_parameters.get("mode") == "filter":
        nearby_clip_results = services.cosmos_gateway.list_clips_near_filtered(
            make_geojson_point(here_latitude, here_longitude), radius_metres, FEED_PAGE_SIZE
        )
        query_mode = "filter"
    else:
        nearby_clip_results = services.cosmos_gateway.list_clips_near(
            make_geojson_point(here_latitude, here_longitude), radius_metres, FEED_PAGE_SIZE
        )
        query_mode = "spatial"
    for clip_summary in nearby_clip_results:
        clip_summary["distanceKm"] = round(clip_summary["distanceMetres"] / 1000, 1)
    response_headers = ru_headers(services.cosmos_gateway, started_at)
    response_headers["x-citypulse-mode"] = query_mode
    return ApiResult(200, {"mode": query_mode, "clips": attach_media_links(nearby_clip_results, services.blob_valet)},
                     response_headers)


def handle_trending(query_parameters, services) -> ApiResult:
    """Read side. Default is one point read on cityTrending, mode=live recomputes from clips."""
    city_entry = find_city(query_parameters.get("city", ""))
    if city_entry is None:
        return error_result(400, "unknown city")
    started_at = time.perf_counter()
    if query_parameters.get("mode") == "live":
        city_clip_documents = services.cosmos_gateway.list_city_clips_for_trending(city_entry.slug)
        trending_body = {"city": city_entry.slug, "cityName": city_entry.display_name, "source": "live",
                         "topClips": rank_clips_for_trending(city_clip_documents)}
    else:
        trending_document = services.cosmos_gateway.read_city_trending(city_entry.slug)
        trending_body = {"city": city_entry.slug, "cityName": city_entry.display_name, "source": "readModel",
                         "topClips": (trending_document or {}).get("topClips", []),
                         "updatedAt": (trending_document or {}).get("updatedAt")}
    attach_media_links(trending_body["topClips"], services.blob_valet)
    return ApiResult(200, trending_body, ru_headers(services.cosmos_gateway, started_at))


def handle_like(request_headers, city_slug, clip_id, services) -> ApiResult:
    signed_in_user = read_signed_in_user(request_headers)
    if signed_in_user is None:
        return error_result(401, "sign in to like")
    if services.cosmos_gateway.read_clip(city_slug, clip_id) is None:
        return error_result(404, "clip not found")
    like_added = services.cosmos_gateway.add_like(LikeRecord(clip_id, signed_in_user.user_id).to_cosmos_document())
    if not like_added:
        return ApiResult(200, {"liked": True, "alreadyLiked": True})
    updated_clip = services.cosmos_gateway.increment_clip_counter(city_slug, clip_id, "likeCount")
    return ApiResult(200, {"liked": True, "likeCount": updated_clip.get("likeCount", 0)})


def handle_add_comment(request_headers, request_body, city_slug, clip_id, services) -> ApiResult:
    signed_in_user = read_signed_in_user(request_headers)
    if signed_in_user is None:
        return error_result(401, "sign in to comment")
    comment_text = str((request_body or {}).get("text", "")).strip()
    if not comment_text or len(comment_text) > MAX_COMMENT_LENGTH:
        return error_result(400, f"comment must be 1 to {MAX_COMMENT_LENGTH} characters")
    if services.cosmos_gateway.read_clip(city_slug, clip_id) is None:
        return error_result(404, "clip not found")
    comment_record = CommentRecord(clip_id, city_slug, signed_in_user.user_id, signed_in_user.display_name, comment_text)
    services.cosmos_gateway.add_comment(comment_record.to_cosmos_document())
    services.cosmos_gateway.increment_clip_counter(city_slug, clip_id, "commentCount")
    return ApiResult(201, {"id": comment_record.id, "authorName": comment_record.author_name,
                           "text": comment_record.text, "createdAt": comment_record.created_at})


def handle_list_comments(clip_id, services) -> ApiResult:
    return ApiResult(200, {"comments": services.cosmos_gateway.list_comments(clip_id)})
