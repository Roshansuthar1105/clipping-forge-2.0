from __future__ import annotations

from pathlib import Path
import httpx

from clipforge.publishers.common import (
    PublishError,
    ensure_success,
    open_http_client,
    upload_binary_to_rupload,
)


class InstagramPublisher:
    """Instagram Reels resumable uploader using rupload.facebook.com (no public URL needed)."""

    def __init__(
        self,
        ig_user_id: str,
        access_token: str,
        api_version: str = "v22.0",
        http_client: httpx.Client | None = None,
    ) -> None:
        self.ig_user_id = ig_user_id
        self.access_token = access_token
        self.api_version = api_version
        self._client = http_client

    def publish(self, video_path: Path, caption: str = "") -> str:
        if not (self.ig_user_id and self.access_token):
            raise PublishError("Instagram credentials (INSTAGRAM_ACCOUNT_ID / token) missing")

        with open_http_client(self._client) as client:
            base = f"https://graph.facebook.com/{self.api_version}"
            container_resp = client.post(
                f"{base}/{self.ig_user_id}/media",
                headers={"Authorization": f"Bearer {self.access_token}"},
                json={
                    "media_type": "REELS",
                    "upload_type": "resumable",
                    "caption": caption[:2200],
                },
            )
            container_data = ensure_success(container_resp, "Instagram media container create")
            container_id = container_data.get("id")
            if not container_id:
                raise PublishError("Instagram container creation missing id")

            rupload_url = f"https://rupload.facebook.com/ig-api-upload/{container_id}"
            upload_binary_to_rupload(client, rupload_url, video_path, self.access_token)

            pub_resp = client.post(
                f"{base}/{self.ig_user_id}/media_publish",
                params={
                    "creation_id": container_id,
                    "access_token": self.access_token,
                },
            )
            pub_data = ensure_success(pub_resp, "Instagram media_publish")
            media_id = pub_data.get("id")
            if not media_id:
                raise PublishError("Instagram media_publish missing id")

            link_resp = client.get(
                f"{base}/{media_id}",
                params={"fields": "permalink", "access_token": self.access_token},
            )
            if link_resp.status_code < 400:
                permalink = link_resp.json().get("permalink")
                if permalink:
                    return str(permalink)
            return f"https://www.instagram.com/reel/{media_id}/"
