# CityPulse, COM769 coursework 2 (Md Irfan)
# One Flex Consumption app serves the pages, the /api routes and the change feed projector.

import json
import logging
from functools import lru_cache
from pathlib import Path

import azure.functions as func

from citypulse import api_handlers
from citypulse.ai_services import ThumbnailInspector, TitleTranslator
from citypulse.blob_valet import BlobValet
from citypulse.cosmos_store import CosmosGateway
from citypulse.settings import CityPulseSettings
from citypulse.trending_projector import TrendingProjector

app = func.FunctionApp(http_auth_level=func.AuthLevel.ANONYMOUS)
logger = logging.getLogger("citypulse")

STATIC_FOLDER = Path(__file__).parent / "static"
STATIC_CONTENT_TYPES = {
    ".html": "text/html; charset=utf-8",
    ".js": "application/javascript; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".svg": "image/svg+xml",
    ".png": "image/png",
}


class CityPulseServices:
    """Clients built once per instance and reused across invocations."""

    def __init__(self, settings: CityPulseSettings):
        self.settings = settings
        self.cosmos_gateway = CosmosGateway(
            settings.cosmos_connection_string, settings.cosmos_database_name, settings.data_prefix
        )
        self.blob_valet = BlobValet(settings.storage_connection_string, settings.data_prefix)
        self.title_translator = TitleTranslator(settings.translator_key, settings.translator_region, settings.title_languages)
        self.thumbnail_inspector = ThumbnailInspector(
            settings.vision_endpoint, settings.vision_key, settings.content_safety_endpoint, settings.content_safety_key
        )


@lru_cache(maxsize=1)
def get_services() -> CityPulseServices:
    return CityPulseServices(CityPulseSettings.from_environment())


def to_http_response(api_result: api_handlers.ApiResult) -> func.HttpResponse:
    response_headers = {"Cache-Control": "no-store"}
    response_headers.update(api_result.headers)
    return func.HttpResponse(
        json.dumps(api_result.body), status_code=api_result.status_code,
        mimetype="application/json", headers=response_headers,
    )


def read_json_body(req: func.HttpRequest):
    try:
        return req.get_json()
    except ValueError:
        return None


@app.route(route="api/health", methods=["GET"])
def health(req: func.HttpRequest) -> func.HttpResponse:
    # used by the smoke test in the pipeline, so it must not touch Cosmos
    settings = CityPulseSettings.from_environment()
    return to_http_response(api_handlers.ApiResult(
        200, {"status": "ok", "stage": settings.deployment_stage, "commit": settings.build_commit}
    ))


@app.route(route="api/cities", methods=["GET"])
def cities(req: func.HttpRequest) -> func.HttpResponse:
    return to_http_response(api_handlers.handle_list_cities())


@app.route(route="api/me", methods=["GET"])
def me(req: func.HttpRequest) -> func.HttpResponse:
    return to_http_response(api_handlers.handle_me(req.headers))


@app.route(route="api/upload-url", methods=["POST"])
def upload_url(req: func.HttpRequest) -> func.HttpResponse:
    return to_http_response(api_handlers.handle_upload_url(req.headers, read_json_body(req), get_services()))


@app.route(route="api/clips", methods=["POST"])
def create_clip(req: func.HttpRequest) -> func.HttpResponse:
    return to_http_response(api_handlers.handle_create_clip(req.headers, read_json_body(req), get_services()))


@app.route(route="api/feed", methods=["GET"])
def feed(req: func.HttpRequest) -> func.HttpResponse:
    return to_http_response(api_handlers.handle_feed(get_services()))


@app.route(route="api/near", methods=["GET"])
def near(req: func.HttpRequest) -> func.HttpResponse:
    return to_http_response(api_handlers.handle_near(req.params, get_services()))


@app.route(route="api/trending", methods=["GET"])
def trending(req: func.HttpRequest) -> func.HttpResponse:
    return to_http_response(api_handlers.handle_trending(req.params, get_services()))


@app.route(route="api/clips/{city}/{clipId}/like", methods=["POST"])
def like_clip(req: func.HttpRequest) -> func.HttpResponse:
    return to_http_response(api_handlers.handle_like(
        req.headers, req.route_params["city"], req.route_params["clipId"], get_services()
    ))


@app.route(route="api/clips/{city}/{clipId}/comments", methods=["GET", "POST"])
def clip_comments(req: func.HttpRequest) -> func.HttpResponse:
    if req.method == "GET":
        return to_http_response(api_handlers.handle_list_comments(req.route_params["clipId"], get_services()))
    return to_http_response(api_handlers.handle_add_comment(
        req.headers, read_json_body(req), req.route_params["city"], req.route_params["clipId"], get_services()
    ))


# single segment on purpose: a catch-all like {*path} also swallowed /api/... in Sazzad's build
@app.route(route="{fileName?}", methods=["GET"])
def static_pages(req: func.HttpRequest) -> func.HttpResponse:
    requested_name = req.route_params.get("fileName") or "index.html"
    requested_path = (STATIC_FOLDER / requested_name).resolve()
    # stop ../ tricks, only files directly inside static/ are served
    if requested_path.parent != STATIC_FOLDER.resolve() or not requested_path.is_file():
        return func.HttpResponse("Not found", status_code=404)
    content_type = STATIC_CONTENT_TYPES.get(requested_path.suffix, "application/octet-stream")
    return func.HttpResponse(
        requested_path.read_bytes(), status_code=200, mimetype=content_type.split(";")[0],
        headers={"Content-Type": content_type, "Cache-Control": "public, max-age=300"},
    )


@app.cosmos_db_trigger(
    arg_name="changed_documents",
    connection="COSMOS_CONN",
    database_name="appdb",
    # %...% is read from app settings, so staging watches stg-clips with its own leases
    container_name="%CLIPS_CONTAINER%",
    lease_container_name="%LEASES_CONTAINER%",
    create_lease_container_if_not_exists=False,
)
def project_city_trending(changed_documents: func.DocumentList) -> None:
    """Change feed trigger, the only writer of the cityTrending read model."""
    changed_clip_documents = [json.loads(changed_document.to_json()) for changed_document in changed_documents]
    TrendingProjector(get_services().cosmos_gateway).project(changed_clip_documents)
