from datetime import datetime, timedelta, timezone

from citypulse import api_handlers
from citypulse.trending_projector import TrendingProjector, rank_clips_for_trending, score_clip_for_trending
from tests.fakes import FakeCosmosGateway, make_services

REFERENCE_TIME = datetime(2027, 1, 2, 12, 0, tzinfo=timezone.utc)


def clip_doc(clip_id, city="vienna", likes=0, comments=0, hours_old=1, visible=True):
    return {
        "id": clip_id, "docType": "clip", "city": city, "title": clip_id, "thumbBlob": f"{clip_id}.jpg",
        "likeCount": likes, "commentCount": comments, "visible": visible,
        "createdAt": (REFERENCE_TIME - timedelta(hours=hours_old)).isoformat(),
    }


def test_comments_weigh_more_than_likes():
    assert score_clip_for_trending(clip_doc("a", comments=1), REFERENCE_TIME) > score_clip_for_trending(
        clip_doc("b", likes=1), REFERENCE_TIME
    )


def test_score_halves_after_half_life():
    fresh_score = score_clip_for_trending(clip_doc("a", likes=3, hours_old=0), REFERENCE_TIME)
    older_score = score_clip_for_trending(clip_doc("a", likes=3, hours_old=12), REFERENCE_TIME)
    assert round(older_score / fresh_score, 2) == 0.5


def test_ranking_skips_hidden_and_keeps_order():
    ranked_summaries = rank_clips_for_trending(
        [clip_doc("quiet"), clip_doc("busy", likes=9), clip_doc("hidden", likes=50, visible=False)], REFERENCE_TIME
    )
    assert [summary["id"] for summary in ranked_summaries] == ["busy", "quiet"]


def test_projector_writes_one_document_per_changed_city():
    fake_gateway = FakeCosmosGateway()
    for document in (clip_doc("v1", likes=2), clip_doc("v2"), clip_doc("w1", city="warsaw")):
        fake_gateway.create_clip(document)
    changed_batch = [clip_doc("v1", likes=2), clip_doc("v2"), clip_doc("w1", city="warsaw"), {"docType": "other"}]

    rewritten_cities = TrendingProjector(fake_gateway).project(changed_batch)

    assert sorted(rewritten_cities) == ["vienna", "warsaw"]
    vienna_document = fake_gateway.trending["vienna"]
    assert vienna_document["id"] == "vienna"
    assert vienna_document["cityName"] == "Vienna"
    assert vienna_document["sourceChangeCount"] == 2
    assert vienna_document["topClips"][0]["id"] == "v1"


def test_read_model_and_live_mode_agree():
    services = make_services()
    for document in (clip_doc("v1", likes=2), clip_doc("v2", comments=3)):
        services.cosmos_gateway.create_clip(document)
    TrendingProjector(services.cosmos_gateway).project(list(services.cosmos_gateway.clips.values()))

    read_model_result = api_handlers.handle_trending({"city": "vienna"}, services)
    live_result = api_handlers.handle_trending({"city": "vienna", "mode": "live"}, services)

    assert read_model_result.body["source"] == "readModel"
    assert live_result.body["source"] == "live"
    assert [clip["id"] for clip in read_model_result.body["topClips"]] == [clip["id"] for clip in live_result.body["topClips"]]
