"""Valet key pattern: short lived SAS links so the browser talks to Blob storage directly."""

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import PurePosixPath

from azure.storage.blob import BlobSasPermissions, BlobServiceClient, generate_blob_sas

VIDEO_CONTAINER = "videos"
THUMB_CONTAINER = "thumbs"
UPLOAD_LINK_MINUTES = 10
# playback links are made fresh on every feed request, so they can stay short
PLAYBACK_LINK_MINUTES = 120
ALLOWED_VIDEO_SUFFIXES = {".mp4", ".webm", ".mov"}


@dataclass
class UploadLinkSet:
    """What the browser needs to PUT the clip and its thumbnail."""

    video_blob_name: str
    thumb_blob_name: str
    video_upload_url: str
    thumb_upload_url: str
    expires_at: str


def build_blob_names(clip_id: str, original_file_name: str):
    """Keeps the original extension only, never the user's file name (avoids odd characters)."""
    video_suffix = PurePosixPath(original_file_name or "").suffix.lower()
    if video_suffix not in ALLOWED_VIDEO_SUFFIXES:
        raise ValueError("only mp4, webm or mov clips are accepted")
    return f"{clip_id}{video_suffix}", f"{clip_id}.jpg"


class BlobValet:
    """Hands out SAS URLs. The account key never leaves the function."""

    def __init__(self, storage_connection_string: str, container_prefix: str = ""):
        self._service_client = BlobServiceClient.from_connection_string(storage_connection_string)
        self.account_name = self._service_client.account_name
        self._account_key = self._service_client.credential.account_key
        self.video_container = f"{container_prefix}{VIDEO_CONTAINER}"
        self.thumb_container = f"{container_prefix}{THUMB_CONTAINER}"

    def _sas_url(self, container_name, blob_name, permission, lifetime_minutes):
        expiry_time = datetime.now(timezone.utc) + timedelta(minutes=lifetime_minutes)
        sas_token = generate_blob_sas(
            account_name=self.account_name,
            container_name=container_name,
            blob_name=blob_name,
            account_key=self._account_key,
            permission=permission,
            expiry=expiry_time,
            # a little start skew because browser clocks drift
            start=datetime.now(timezone.utc) - timedelta(minutes=2),
        )
        blob_url = f"https://{self.account_name}.blob.core.windows.net/{container_name}/{blob_name}"
        return f"{blob_url}?{sas_token}", expiry_time

    def create_upload_links(self, clip_id: str, original_file_name: str) -> UploadLinkSet:
        video_blob_name, thumb_blob_name = build_blob_names(clip_id, original_file_name)
        write_permission = BlobSasPermissions(create=True, write=True)
        video_upload_url, expiry_time = self._sas_url(self.video_container, video_blob_name, write_permission, UPLOAD_LINK_MINUTES)
        thumb_upload_url, _ = self._sas_url(self.thumb_container, thumb_blob_name, write_permission, UPLOAD_LINK_MINUTES)
        return UploadLinkSet(
            video_blob_name=video_blob_name,
            thumb_blob_name=thumb_blob_name,
            video_upload_url=video_upload_url,
            thumb_upload_url=thumb_upload_url,
            expires_at=expiry_time.isoformat(timespec="seconds"),
        )

    def playback_url(self, video_blob_name: str) -> str:
        return self._sas_url(self.video_container, video_blob_name, BlobSasPermissions(read=True), PLAYBACK_LINK_MINUTES)[0]

    def thumb_url(self, thumb_blob_name: str) -> str:
        return self._sas_url(self.thumb_container, thumb_blob_name, BlobSasPermissions(read=True), PLAYBACK_LINK_MINUTES)[0]

    def video_exists(self, video_blob_name: str) -> bool:
        return self._service_client.get_blob_client(self.video_container, video_blob_name).exists()

    def read_thumbnail_bytes(self, thumb_blob_name: str) -> bytes:
        blob_client = self._service_client.get_blob_client(self.thumb_container, thumb_blob_name)
        return blob_client.download_blob().readall()
