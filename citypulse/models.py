"""Dataclasses for the write model (clips, comments, likes) and the read model (city trending)."""

import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def new_clip_id() -> str:
    # short hex is enough here and reads better in blob names than a full uuid
    return uuid.uuid4().hex[:16]


@dataclass
class ClipRecord:
    """A clip document in the clips container (partition key /city)."""

    id: str
    city: str
    city_name: str
    title: str
    location: dict
    video_blob_name: str
    thumb_blob_name: str
    creator_id: str
    creator_name: str
    credit: str = ""
    title_translations: dict = field(default_factory=dict)
    vision_tags: list = field(default_factory=list)
    moderation: dict = field(default_factory=dict)
    visible: bool = True
    like_count: int = 0
    comment_count: int = 0
    created_at: str = field(default_factory=utc_now_iso)

    def to_cosmos_document(self) -> dict:
        """Cosmos keeps camelCase keys so the browser can use them as they are."""
        return {
            "id": self.id,
            "docType": "clip",
            "city": self.city,
            "cityName": self.city_name,
            "title": self.title,
            "titleTranslations": self.title_translations,
            "location": self.location,
            "videoBlob": self.video_blob_name,
            "thumbBlob": self.thumb_blob_name,
            "creatorId": self.creator_id,
            "creatorName": self.creator_name,
            "credit": self.credit,
            "tags": self.vision_tags,
            "moderation": self.moderation,
            "visible": self.visible,
            "likeCount": self.like_count,
            "commentCount": self.comment_count,
            "createdAt": self.created_at,
        }


@dataclass
class CommentRecord:
    """A comment in the comments container (partition key /clipId)."""

    clip_id: str
    city: str
    author_id: str
    author_name: str
    text: str
    id: str = field(default_factory=lambda: uuid.uuid4().hex)
    created_at: str = field(default_factory=utc_now_iso)

    def to_cosmos_document(self) -> dict:
        return {
            "id": self.id,
            "clipId": self.clip_id,
            "city": self.city,
            "authorId": self.author_id,
            "authorName": self.author_name,
            "text": self.text,
            "createdAt": self.created_at,
        }


@dataclass
class LikeRecord:
    """One like per user per clip. The id is fixed so a second like is a 409, not a duplicate."""

    clip_id: str
    user_id: str
    created_at: str = field(default_factory=utc_now_iso)

    @property
    def id(self) -> str:
        return f"{self.clip_id}:{self.user_id}"

    def to_cosmos_document(self) -> dict:
        return {"id": self.id, "clipId": self.clip_id, "userId": self.user_id, "createdAt": self.created_at}


@dataclass
class CityTrendingDocument:
    """Read model row in cityTrending (partition key /city), written only by the projector."""

    city: str
    city_name: str
    top_clips: list
    clip_count: int
    source_change_count: int = 0
    updated_at: str = field(default_factory=utc_now_iso)

    def to_cosmos_document(self) -> dict:
        # id equals the city so the read side is a single point read
        return {
            "id": self.city,
            "city": self.city,
            "cityName": self.city_name,
            "topClips": self.top_clips,
            "clipCount": self.clip_count,
            "sourceChangeCount": self.source_change_count,
            "updatedAt": self.updated_at,
        }
