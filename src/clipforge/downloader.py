from __future__ import annotations

import asyncio
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable

import yt_dlp


_VIDEO_ID_RE = re.compile(
    r"(?:youtube\.com/(?:watch\?.*?v=|shorts/|live/)|youtu\.be/)([A-Za-z0-9_-]{6,})"
)


@dataclass(frozen=True)
class DownloadResult:
    video_id: str
    title: str
    duration_sec: float
    video_path: Path


def extract_video_id(youtube_url: str) -> str:
    match = _VIDEO_ID_RE.search(youtube_url.strip())
    if not match:
        raise ValueError(f"Could not extract YouTube video ID from URL: {youtube_url}")
    return match.group(1)


def _download_sync(
    youtube_url: str,
    sources_dir: Path,
    cookies_path: Path | None = None,
    on_progress: Callable[[float], None] | None = None,
    ydl_factory: Callable[[dict[str, Any]], Any] = yt_dlp.YoutubeDL,
) -> DownloadResult:
    video_id = extract_video_id(youtube_url)
    target_dir = Path(sources_dir) / video_id
    target_dir.mkdir(parents=True, exist_ok=True)

    def _progress_hook(status_dict: dict[str, Any]) -> None:
        if not on_progress:
            return
        status = status_dict.get("status")
        if status == "downloading":
            total = status_dict.get("total_bytes") or status_dict.get("total_bytes_estimate")
            downloaded = status_dict.get("downloaded_bytes") or 0
            if total:
                on_progress(min(99.0, round(downloaded / total * 100.0, 2)))
        elif status == "finished":
            on_progress(100.0)

    opts: dict[str, Any] = {
        "format": "bestvideo[ext=mp4]+bestaudio[ext=m4a]/best[ext=mp4]/best",
        "merge_output_format": "mp4",
        "outtmpl": str(target_dir / "%(id)s.%(ext)s"),
        "quiet": True,
        "no_warnings": True,
        "noplaylist": True,
        "progress_hooks": [_progress_hook],
    }
    if cookies_path and cookies_path.exists():
        opts["cookiefile"] = str(cookies_path)

    with ydl_factory(opts) as ydl:
        info = ydl.extract_info(youtube_url, download=True)

    resolved_id = str(info.get("id") or video_id)
    title = str(info.get("title") or resolved_id)
    duration = float(info.get("duration") or 0.0)

    requested = info.get("requested_downloads") or []
    if requested and requested[0].get("filepath"):
        video_path = Path(requested[0]["filepath"])
    else:
        mp4_candidates = sorted(target_dir.glob("*.mp4"))
        if not mp4_candidates:
            raise FileNotFoundError(f"Downloaded MP4 not found in {target_dir}")
        video_path = mp4_candidates[0]

    return DownloadResult(
        video_id=resolved_id,
        title=title,
        duration_sec=duration,
        video_path=video_path,
    )


async def download_video(
    youtube_url: str,
    sources_dir: Path,
    cookies_path: Path | None = None,
    on_progress: Callable[[float], None] | None = None,
    ydl_factory: Callable[[dict[str, Any]], Any] = yt_dlp.YoutubeDL,
) -> DownloadResult:
    """Download a YouTube video asynchronously without blocking the event loop."""
    return await asyncio.to_thread(
        _download_sync,
        youtube_url,
        sources_dir,
        cookies_path,
        on_progress,
        ydl_factory,
    )


def download_video_sync(
    youtube_url: str,
    sources_dir: Path,
    cookies_path: Path | None = None,
    on_progress: Callable[[float], None] | None = None,
) -> DownloadResult:
    """Synchronous download helper for RQ worker jobs."""
    return _download_sync(youtube_url, sources_dir, cookies_path, on_progress)
