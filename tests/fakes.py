"""In-memory stand-ins for Cosmos, Blob and the AI services, so tests run without Azure."""

import base64
import json
from types import SimpleNamespace

from citypulse.blob_valet import UploadLinkSet, build_blob_names


def principal_headers(user_id="google-123", display_name="Test Traveller"):
    """Builds the headers Easy Auth would add for a signed-in Google user."""
    principal = {
        "auth_typ": "google",
        "claims": [{"typ": "name", "val": display_name}],
    }
    encoded_principal = base64.b64encode(json.dumps(principal).encode()).decode()
    return {"x-ms-client-principal": encoded_principal, "x-ms-client-principal-id": user_id}


class FakeCosmosGateway:
    def __init__(self):
        self.clips = {}
        self.comments = []
        self.likes = set()
        self.trending = {}
        self.last_request_charge = 1.0

    def create_clip(self, clip_document):
        self.clips[(clip_document["city"], clip_document["id"])] = dict(clip_document)
        return clip_document

    def read_clip(self, city_slug, clip_id):
        return self.clips.get((city_slug, clip_id))

    def increment_clip_counter(self, city_slug, clip_id, counter_field, step=1):
        clip_document = self.clips[(city_slug, clip_id)]
        clip_document[counter_field] = clip_document.get(counter_field, 0) + step
        return clip_document

    def list_latest_clips(self, list_limit=20):
        visible_clips = [dict(doc) for doc in self.clips.values() if doc["visible"]]
        return sorted(visible_clips, key=lambda doc: doc["createdAt"], reverse=True)[:list_limit]

    def list_all_visible_clips(self):
        return [dict(doc) for doc in self.clips.values() if doc["visible"]]

    def list_clips_near(self, here_point, radius_metres, list_limit=20):
        # the fake reuses haversine, the real one relies on ST_DISTANCE
        from citypulse.geo import haversine_distance_metres
        here_longitude, here_latitude = here_point["coordinates"]
        nearby_clips = []
        for clip_document in self.list_all_visible_clips():
            clip_longitude, clip_latitude = clip_document["location"]["coordinates"]
            clip_document["distanceMetres"] = haversine_distance_metres(here_latitude, here_longitude, clip_latitude, clip_longitude)
            if clip_document["distanceMetres"] < radius_metres:
                nearby_clips.append(clip_document)
        return sorted(nearby_clips, key=lambda doc: doc["distanceMetres"])[:list_limit]

    def list_clips_near_filtered(self, here_point, radius_metres, list_limit=20):
        return self.list_clips_near(here_point, radius_metres, list_limit)

    def list_city_clips_for_trending(self, city_slug):
        return [dict(doc) for (city, _), doc in self.clips.items() if city == city_slug]

    def read_city_trending(self, city_slug):
        return self.trending.get(city_slug)

    def upsert_city_trending(self, trending_document):
        self.trending[trending_document["city"]] = trending_document

    def add_like(self, like_document):
        if like_document["id"] in self.likes:
            return False
        self.likes.add(like_document["id"])
        return True

    def add_comment(self, comment_document):
        self.comments.append(comment_document)
        return comment_document

    def list_comments(self, clip_id, list_limit=50):
        return [comment for comment in self.comments if comment["clipId"] == clip_id][:list_limit]


class FakeBlobValet:
    def __init__(self, existing_blobs=None):
        self.existing_blobs = set(existing_blobs or [])

    def create_upload_links(self, clip_id, original_file_name):
        video_blob_name, thumb_blob_name = build_blob_names(clip_id, original_file_name)
        return UploadLinkSet(video_blob_name, thumb_blob_name, "https://fake/v?sas", "https://fake/t?sas", "2030-01-01T00:00:00+00:00")

    def playback_url(self, video_blob_name):
        return f"https://fake/videos/{video_blob_name}?sig=read"

    def thumb_url(self, thumb_blob_name):
        return f"https://fake/thumbs/{thumb_blob_name}?sig=read"

    def video_exists(self, video_blob_name):
        return video_blob_name in self.existing_blobs

    def read_thumbnail_bytes(self, thumb_blob_name):
        return b"\xff\xd8fakejpeg"


class FakeTranslator:
    def translate(self, title_text):
        return {"fr": f"fr:{title_text}"}


class FakeInspector:
    def __init__(self, severities=None):
        self.severities = severities or {"Hate": 0, "Sexual": 0, "Violence": 0, "SelfHarm": 0}

    def suggest_tags(self, thumbnail_bytes):
        return ["city", "street"]

    def check_safety(self, thumbnail_bytes):
        return {"checked": True, "severities": dict(self.severities)}


def make_services(existing_blobs=None, severities=None):
    return SimpleNamespace(
        cosmos_gateway=FakeCosmosGateway(),
        blob_valet=FakeBlobValet(existing_blobs),
        title_translator=FakeTranslator(),
        thumbnail_inspector=FakeInspector(severities),
    )
