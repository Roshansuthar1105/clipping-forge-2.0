from pathlib import Path
import pytest

from clipforge.downloader import download_video, extract_video_id


def test_extract_video_id_supports_all_youtube_url_forms():
    assert extract_video_id("https://www.youtube.com/watch?v=dQw4w9WgXcQ") == "dQw4w9WgXcQ"
    assert extract_video_id("https://youtu.be/dQw4w9WgXcQ?t=12") == "dQw4w9WgXcQ"
    assert extract_video_id("https://www.youtube.com/shorts/abcDEF12345") == "abcDEF12345"
    assert extract_video_id("https://m.youtube.com/live/xyz98765432") == "xyz98765432"


def test_extract_video_id_rejects_invalid_url():
    with pytest.raises(ValueError):
        extract_video_id("https://example.com/video")


async def test_download_video_stores_in_sources_video_id_dir(tmp_path: Path):
    progress_events: list[float] = []

    class FakeYDL:
        def __init__(self, opts):
            self.opts = opts

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def extract_info(self, url, download=True):
            out_dir = Path(self.opts["outtmpl"]).parent
            out_dir.mkdir(parents=True, exist_ok=True)
            video_file = out_dir / "source.mp4"
            video_file.write_bytes(b"fake-mp4-data")
            for hook in self.opts.get("progress_hooks", []):
                hook({"status": "downloading", "downloaded_bytes": 50, "total_bytes": 100})
                hook({"status": "finished", "filename": str(video_file)})
            return {
                "id": "vid12345678",
                "title": "Hindi Podcast",
                "duration": 125.0,
                "requested_downloads": [{"filepath": str(video_file)}],
            }

    result = await download_video(
        "https://www.youtube.com/watch?v=vid12345678",
        sources_dir=tmp_path,
        on_progress=progress_events.append,
        ydl_factory=FakeYDL,
    )

    assert result.video_id == "vid12345678"
    assert result.title == "Hindi Podcast"
    assert result.duration_sec == 125.0
    assert result.video_path.parent == tmp_path / "vid12345678"
    assert result.video_path.exists()
    assert progress_events == [50.0, 100.0]
