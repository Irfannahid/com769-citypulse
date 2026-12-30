"""All Cosmos DB reads and writes live here, so handlers and tests can swap in a fake."""

import logging

from azure.cosmos import CosmosClient, exceptions

logger = logging.getLogger(__name__)

CLIPS_CONTAINER = "clips"
COMMENTS_CONTAINER = "comments"
LIKES_CONTAINER = "likes"
TRENDING_CONTAINER = "cityTrending"

# projection used by every list query, SELECT * would drag moderation details along too
CLIP_LIST_FIELDS = (
    "c.id, c.city, c.cityName, c.title, c.titleTranslations, c.location, c.videoBlob, c.thumbBlob, "
    "c.creatorName, c.credit, c.tags, c.likeCount, c.commentCount, c.createdAt"
)


class CosmosGateway:
    """Thin wrapper around the Cosmos SDK. The last request charge is kept for the RU evidence."""

    def __init__(self, connection_string: str, database_name: str, container_prefix: str = ""):
        self._connection_string = connection_string
        self._database_name = database_name
        self._container_prefix = container_prefix
        self._database_client = None
        self.last_request_charge = 0.0

    def _container(self, container_name: str):
        # lazy, so a cold start that only serves HTML never opens a Cosmos connection
        if self._database_client is None:
            cosmos_client = CosmosClient.from_connection_string(self._connection_string)
            self._database_client = cosmos_client.get_database_client(self._database_name)
        return self._database_client.get_container_client(f"{self._container_prefix}{container_name}")

    def _remember_charge(self, container_client):
        response_headers = container_client.client_connection.last_response_headers or {}
        self.last_request_charge = float(response_headers.get("x-ms-request-charge", 0) or 0)

    def _run_query(self, container_name, query_text, query_parameters=None, partition_key=None, max_items=None):
        """Runs a query and adds up the RU of every page, not just the last one."""
        container_client = self._container(container_name)
        query_options = {"parameters": query_parameters or []}
        if partition_key is not None:
            query_options["partition_key"] = partition_key
        else:
            query_options["enable_cross_partition_query"] = True
        if max_items:
            query_options["max_item_count"] = max_items
        query_pages = container_client.query_items(query_text, **query_options).by_page()
        collected_items = []
        total_charge = 0.0
        for query_page in query_pages:
            collected_items.extend(list(query_page))
            response_headers = container_client.client_connection.last_response_headers or {}
            total_charge += float(response_headers.get("x-ms-request-charge", 0) or 0)
            if max_items and len(collected_items) >= max_items:
                break
        self.last_request_charge = round(total_charge, 2)
        return collected_items[:max_items] if max_items else collected_items

    def create_clip(self, clip_document: dict) -> dict:
        container_client = self._container(CLIPS_CONTAINER)
        created_document = container_client.create_item(clip_document)
        self._remember_charge(container_client)
        return created_document

    def read_clip(self, city_slug: str, clip_id: str):
        container_client = self._container(CLIPS_CONTAINER)
        try:
            clip_document = container_client.read_item(clip_id, partition_key=city_slug)
        except exceptions.CosmosResourceNotFoundError:
            return None
        self._remember_charge(container_client)
        return clip_document

    def increment_clip_counter(self, city_slug: str, clip_id: str, counter_field: str, step: int = 1) -> dict:
        """Patch increment, so two likes at once cannot overwrite each other."""
        container_client = self._container(CLIPS_CONTAINER)
        patched_document = container_client.patch_item(
            clip_id, partition_key=city_slug, patch_operations=[{"op": "incr", "path": f"/{counter_field}", "value": step}]
        )
        self._remember_charge(container_client)
        return patched_document

    def list_latest_clips(self, list_limit: int = 20) -> list:
        query_text = f"SELECT TOP @limit {CLIP_LIST_FIELDS} FROM c WHERE c.docType = 'clip' AND c.visible = true ORDER BY c.createdAt DESC"
        return self._run_query(CLIPS_CONTAINER, query_text, [{"name": "@limit", "value": list_limit}])

    def list_clips_near(self, here_point: dict, radius_metres: int, list_limit: int = 20) -> list:
        """Spatial index path, Cosmos does the distance sort and the TOP."""
        # ORDER BY ST_DISTANCE only became possible in Nov 2025, see evidence log E08
        query_text = (
            f"SELECT TOP @limit {CLIP_LIST_FIELDS}, ST_DISTANCE(c.location, @here) AS distanceMetres FROM c "
            "WHERE c.docType = 'clip' AND c.visible = true AND ST_DISTANCE(c.location, @here) < @radius "
            "ORDER BY ST_DISTANCE(c.location, @here)"
        )
        return self._run_query(
            CLIPS_CONTAINER,
            query_text,
            [{"name": "@here", "value": here_point}, {"name": "@radius", "value": radius_metres},
             {"name": "@limit", "value": list_limit}],
        )

    def list_clips_near_filtered(self, here_point: dict, radius_metres: int, list_limit: int = 20) -> list:
        """Older version kept for the comparison: index filter only, sort in Python."""
        query_text = (
            f"SELECT {CLIP_LIST_FIELDS}, ST_DISTANCE(c.location, @here) AS distanceMetres FROM c "
            "WHERE c.docType = 'clip' AND c.visible = true AND ST_DISTANCE(c.location, @here) < @radius"
        )
        nearby_clip_results = self._run_query(
            CLIPS_CONTAINER, query_text, [{"name": "@here", "value": here_point}, {"name": "@radius", "value": radius_metres}]
        )
        nearby_clip_results.sort(key=lambda clip_summary: clip_summary["distanceMetres"])
        return nearby_clip_results[:list_limit]

    def list_all_visible_clips(self) -> list:
        """Full scan path, kept only to compare RU and latency against the spatial query."""
        query_text = f"SELECT {CLIP_LIST_FIELDS} FROM c WHERE c.docType = 'clip' AND c.visible = true"
        return self._run_query(CLIPS_CONTAINER, query_text)

    def list_city_clips_for_trending(self, city_slug: str) -> list:
        query_text = (
            "SELECT c.id, c.title, c.thumbBlob, c.likeCount, c.commentCount, c.createdAt, c.visible "
            "FROM c WHERE c.docType = 'clip' AND c.city = @city"
        )
        return self._run_query(CLIPS_CONTAINER, query_text, [{"name": "@city", "value": city_slug}], partition_key=city_slug)

    def read_city_trending(self, city_slug: str):
        container_client = self._container(TRENDING_CONTAINER)
        try:
            trending_document = container_client.read_item(city_slug, partition_key=city_slug)
        except exceptions.CosmosResourceNotFoundError:
            return None
        self._remember_charge(container_client)
        return trending_document

    def upsert_city_trending(self, trending_document: dict) -> None:
        container_client = self._container(TRENDING_CONTAINER)
        container_client.upsert_item(trending_document)
        self._remember_charge(container_client)

    def add_like(self, like_document: dict) -> bool:
        """Returns False when this user already liked the clip."""
        container_client = self._container(LIKES_CONTAINER)
        try:
            container_client.create_item(like_document)
        except exceptions.CosmosResourceExistsError:
            return False
        self._remember_charge(container_client)
        return True

    def add_comment(self, comment_document: dict) -> dict:
        container_client = self._container(COMMENTS_CONTAINER)
        created_document = container_client.create_item(comment_document)
        self._remember_charge(container_client)
        return created_document

    def list_comments(self, clip_id: str, list_limit: int = 50) -> list:
        query_text = (
            "SELECT TOP @limit c.id, c.authorName, c.text, c.createdAt FROM c "
            "WHERE c.clipId = @clipId ORDER BY c.createdAt DESC"
        )
        return self._run_query(
            COMMENTS_CONTAINER,
            query_text,
            [{"name": "@limit", "value": list_limit}, {"name": "@clipId", "value": clip_id}],
            partition_key=clip_id,
        )
