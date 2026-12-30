"""CQRS read side: turns clip changes from the change feed into cityTrending documents."""

import logging
from datetime import datetime, timezone

from citypulse.cities import find_city
from citypulse.models import CityTrendingDocument

logger = logging.getLogger(__name__)

TRENDING_LIST_LENGTH = 10
# half a day of age halves the score, so fresh clips can still climb
TRENDING_HALF_LIFE_HOURS = 12


def score_clip_for_trending(clip_document: dict, reference_time: datetime) -> float:
    """Likes count once, comments twice (more effort), then an age decay."""
    engagement_points = clip_document.get("likeCount", 0) + 2 * clip_document.get("commentCount", 0) + 1
    try:
        created_time = datetime.fromisoformat(clip_document["createdAt"])
    except (KeyError, ValueError):
        created_time = reference_time
    if created_time.tzinfo is None:
        created_time = created_time.replace(tzinfo=timezone.utc)
    age_hours = max((reference_time - created_time).total_seconds() / 3600, 0)
    return round(engagement_points * 0.5 ** (age_hours / TRENDING_HALF_LIFE_HOURS), 4)


def rank_clips_for_trending(city_clip_documents, reference_time=None, list_length=TRENDING_LIST_LENGTH) -> list:
    """Shared by the projector and the live (no read model) path, so both rank the same way.

    Args:
        city_clip_documents: clip documents from one city partition.
        reference_time: time used for the age decay, defaults to now.
        list_length: how many clips to keep.

    Returns:
        Small summaries, highest score first.
    """
    reference_time = reference_time or datetime.now(timezone.utc)
    ranked_summaries = []
    for clip_document in city_clip_documents:
        if not clip_document.get("visible", True):
            continue
        ranked_summaries.append(
            {
                "id": clip_document["id"],
                "title": clip_document.get("title", ""),
                "thumbBlob": clip_document.get("thumbBlob", ""),
                "likeCount": clip_document.get("likeCount", 0),
                "commentCount": clip_document.get("commentCount", 0),
                "score": score_clip_for_trending(clip_document, reference_time),
            }
        )
    ranked_summaries.sort(key=lambda summary: summary["score"], reverse=True)
    return ranked_summaries[:list_length]


class TrendingProjector:
    """Rebuilds one cityTrending document per city touched by a change feed batch."""

    def __init__(self, cosmos_gateway):
        self.cosmos_gateway = cosmos_gateway

    @staticmethod
    def find_changed_cities(changed_documents) -> dict:
        """Counts how many changes landed in each city. Likes and comments arrive as clip changes."""
        change_count_by_city = {}
        for changed_document in changed_documents:
            if changed_document.get("docType") != "clip" or not changed_document.get("city"):
                continue
            city_slug = changed_document["city"]
            change_count_by_city[city_slug] = change_count_by_city.get(city_slug, 0) + 1
        return change_count_by_city

    def project(self, changed_documents) -> list:
        """Runs the projection for a batch and returns the cities it rewrote."""
        change_count_by_city = self.find_changed_cities(changed_documents)
        rewritten_cities = []
        for city_slug, change_count in change_count_by_city.items():
            # re-reading the whole partition is simpler than applying deltas,
            # and a city only holds tens of clips here
            city_clip_documents = self.cosmos_gateway.list_city_clips_for_trending(city_slug)
            city_entry = find_city(city_slug)
            city_trending_document = CityTrendingDocument(
                city=city_slug,
                city_name=city_entry.display_name if city_entry else city_slug,
                top_clips=rank_clips_for_trending(city_clip_documents),
                clip_count=len(city_clip_documents),
                source_change_count=change_count,
            )
            self.cosmos_gateway.upsert_city_trending(city_trending_document.to_cosmos_document())
            rewritten_cities.append(city_slug)
        logger.info("trending projector rewrote %s from %s changes", rewritten_cities, len(changed_documents))
        return rewritten_cities
