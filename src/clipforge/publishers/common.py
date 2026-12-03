from __future__ import annotations

from contextlib import contextmanager
from pathlib import Path
from typing import Iterator
import httpx


class PublishError(RuntimeError):
    """Raised when a social publishing API call fails."""


@contextmanager
def open_http_client(
    injected_client: httpx.Client | None,
    timeout: float = 300.0,
) -> Iterator[httpx.Client]:
    """Yield an injected httpx.Client or manage a temporary one safely."""
    if injected_client is not None:
        yield injected_client
        return
    with httpx.Client(timeout=timeout) as client:
        yield client


def ensure_success(response: httpx.Response, context: str) -> dict:
    if response.status_code >= 400:
        raise PublishError(f"{context} failed ({response.status_code}): {response.text}")
    if not response.content:
        return {}
    try:
        return response.json()
    except ValueError:
        return {"raw": response.text}


def upload_binary_to_rupload(
    client: httpx.Client,
    upload_url: str,
    video_path: Path,
    access_token: str,
    content_type: str = "application/octet-stream",
) -> dict:
    """Upload a local video binary directly to Meta's rupload.facebook.com endpoint."""
    data = video_path.read_bytes()
    headers = {
        "Authorization": f"OAuth {access_token}",
        "offset": "0",
        "file_size": str(len(data)),
        "Content-Type": content_type,
    }
    resp = client.post(upload_url, headers=headers, content=data, timeout=300.0)
    return ensure_success(resp, f"rupload POST {upload_url}")
