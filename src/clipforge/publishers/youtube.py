from __future__ import annotations

import re
from pathlib import Path
import httpx

from clipforge.publishers.common import PublishError, ensure_success, open_http_client


_RANGE_END_RE = re.compile(r"bytes=\d+-(\d+)")


class YouTubePublisher:
    """YouTube Data API v3 chunked resumable uploader with breakpoint resume."""

    TOKEN_URL = "https://oauth2.googleapis.com/token"
    INIT_UPLOAD_URL = (
        "https://www.googleapis.com/upload/youtube/v3/videos"
        "?uploadType=resumable&part=snippet,status"
    )
    DEFAULT_CHUNK_SIZE = 8 * 1024 * 1024

    def __init__(
        self,
        client_id: str,
        client_secret: str,
        refresh_token: str,
        http_client: httpx.Client | None = None,
        chunk_size: int = DEFAULT_CHUNK_SIZE,
    ) -> None:
        self.client_id = client_id
        self.client_secret = client_secret
        self.refresh_token = refresh_token
        self._client = http_client
        self.chunk_size = max(256, chunk_size)

    def _refresh_access_token(self, client: httpx.Client) -> str:
        if not (self.client_id and self.client_secret and self.refresh_token):
            raise PublishError("YouTube OAuth credentials / refresh_token not configured")
        resp = client.post(
            self.TOKEN_URL,
            data={
                "client_id": self.client_id,
                "client_secret": self.client_secret,
                "refresh_token": self.refresh_token,
                "grant_type": "refresh_token",
            },
        )
        data = ensure_success(resp, "YouTube token refresh")
        token = data.get("access_token")
        if not token:
            raise PublishError("YouTube token refresh response missing access_token")
        return str(token)

    def _query_uploaded_offset(
        self,
        client: httpx.Client,
        upload_uri: str,
        access_token: str,
        total_size: int,
    ) -> int:
        probe = client.put(
            upload_uri,
            headers={
                "Authorization": f"Bearer {access_token}",
                "Content-Range": f"bytes */{total_size}",
            },
            content=b"",
        )
        if probe.status_code == 308:
            range_header = probe.headers.get("Range") or probe.headers.get("range") or ""
            match = _RANGE_END_RE.search(range_header)
            return int(match.group(1)) + 1 if match else 0
        if probe.status_code < 400:
            return total_size
        raise PublishError(f"YouTube upload resume probe failed ({probe.status_code}): {probe.text}")

    def _upload_chunks(
        self,
        client: httpx.Client,
        upload_uri: str,
        access_token: str,
        file_bytes: bytes,
        max_resume_attempts: int = 3,
    ) -> dict:
        total_size = len(file_bytes)
        offset = 0
        resumes = 0

        while offset < total_size:
            end = min(offset + self.chunk_size, total_size)
            chunk = file_bytes[offset:end]
            headers = {
                "Authorization": f"Bearer {access_token}",
                "Content-Type": "video/mp4",
                "Content-Length": str(len(chunk)),
                "Content-Range": f"bytes {offset}-{end - 1}/{total_size}",
            }
            try:
                resp = client.put(upload_uri, headers=headers, content=chunk, timeout=600.0)
            except httpx.TransportError as exc:
                resumes += 1
                if resumes > max_resume_attempts:
                    raise PublishError(f"YouTube upload interrupted repeatedly: {exc}") from exc
                offset = self._query_uploaded_offset(client, upload_uri, access_token, total_size)
                continue

            if resp.status_code == 308:
                range_header = resp.headers.get("Range") or resp.headers.get("range") or ""
                match = _RANGE_END_RE.search(range_header)
                offset = int(match.group(1)) + 1 if match else end
                continue
            if resp.status_code in {500, 502, 503, 504} and resumes < max_resume_attempts:
                resumes += 1
                offset = self._query_uploaded_offset(client, upload_uri, access_token, total_size)
                continue
            return ensure_success(resp, "YouTube resumable binary PUT")

        raise PublishError("YouTube resumable upload loop exited without video metadata")

    def publish(
        self,
        video_path: Path,
        title: str,
        description: str = "",
        tags: list[str] | None = None,
        privacy_status: str = "public",
    ) -> str:
        with open_http_client(self._client) as client:
            access_token = self._refresh_access_token(client)
            file_bytes = video_path.read_bytes()
            metadata = {
                "snippet": {
                    "title": title[:100],
                    "description": description[:5000],
                    "tags": [t.lstrip("#") for t in (tags or [])][:15],
                    "categoryId": "22",
                },
                "status": {
                    "privacyStatus": privacy_status,
                    "selfDeclaredMadeForKids": False,
                },
            }
            init_resp = client.post(
                self.INIT_UPLOAD_URL,
                headers={
                    "Authorization": f"Bearer {access_token}",
                    "Content-Type": "application/json; charset=UTF-8",
                    "X-Upload-Content-Length": str(len(file_bytes)),
                    "X-Upload-Content-Type": "video/mp4",
                },
                json=metadata,
            )
            ensure_success(init_resp, "YouTube resumable session init")
            upload_uri = init_resp.headers.get("Location") or init_resp.headers.get("location")
            if not upload_uri:
                raise PublishError("YouTube resumable init missing Location header")

            result = self._upload_chunks(client, upload_uri, access_token, file_bytes)
            video_id = result.get("id")
            if not video_id:
                raise PublishError("YouTube upload completed without video id")
            return f"https://www.youtube.com/shorts/{video_id}"
