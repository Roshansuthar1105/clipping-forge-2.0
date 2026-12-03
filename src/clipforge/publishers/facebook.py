from __future__ import annotations

from pathlib import Path
import httpx

from clipforge.publishers.common import (
    PublishError,
    ensure_success,
    open_http_client,
    upload_binary_to_rupload,
)


class FacebookPublisher:
    """Facebook Page Reels resumable uploader using rupload.facebook.com."""

    def __init__(
        self,
        page_id: str,
        access_token: str,
        api_version: str = "v22.0",
        http_client: httpx.Client | None = None,
    ) -> None:
        self.page_id = page_id
        self.access_token = access_token
        self.api_version = api_version
        self._client = http_client

    def publish(self, video_path: Path, description: str = "") -> str:
        if not (self.page_id and self.access_token):
            raise PublishError("Facebook credentials (FACEBOOK_PAGE_ID / token) missing")

        with open_http_client(self._client) as client:
            endpoint = f"https://graph.facebook.com/{self.api_version}/{self.page_id}/video_reels"
            start_resp = client.post(
                endpoint,
                params={"upload_phase": "start", "access_token": self.access_token},
            )
            start_data = ensure_success(start_resp, "Facebook Reels upload_phase=start")
            video_id = start_data.get("video_id")
            upload_url = start_data.get("upload_url") or (
                f"https://rupload.facebook.com/video-upload/{video_id}"
            )
            if not video_id:
                raise PublishError("Facebook Reels start response missing video_id")

            upload_binary_to_rupload(client, upload_url, video_path, self.access_token)

            finish_resp = client.post(
                endpoint,
                params={
                    "upload_phase": "finish",
                    "video_id": video_id,
                    "video_state": "PUBLISHED",
                    "description": description[:2200],
                    "access_token": self.access_token,
                },
            )
            ensure_success(finish_resp, "Facebook Reels upload_phase=finish")
            return f"https://www.facebook.com/reel/{video_id}"
