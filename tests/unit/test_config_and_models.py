from pathlib import Path
import pytest

from clipforge.config import Settings, load_settings
from clipforge.models import (
    ClipMode,
    JobCreateRequest,
    JobStatus,
    PartLabelFormat,
    Platform,
    SubtitleStyle,
)


def test_job_create_request_defaults():
    req = JobCreateRequest(youtube_url="https://www.youtube.com/watch?v=dQw4w9WgXcQ")
    assert req.clip_mode == ClipMode.AUTO_HIGHLIGHT
    assert req.clip_duration == 60
    assert req.part_label_format == PartLabelFormat.PART_OF_TOTAL
    assert req.subtitle_style == SubtitleStyle.YELLOW_BOLD
    assert req.platforms == []
    assert req.add_title_overlay is True


def test_job_create_request_rejects_invalid_duration():
    with pytest.raises(ValueError):
        JobCreateRequest(youtube_url="https://youtu.be/abc123", clip_duration=5)
    with pytest.raises(ValueError):
        JobCreateRequest(youtube_url="https://youtu.be/abc123", clip_duration=600)


def test_job_create_request_rejects_non_youtube_url():
    with pytest.raises(ValueError):
        JobCreateRequest(youtube_url="https://vimeo.com/123456")


def test_settings_loads_defaults_and_creates_directories(tmp_path: Path):
    settings = Settings(
        sqlite_path=tmp_path / "data" / "clipforge.db",
        sources_dir=tmp_path / "sources",
        outputs_dir=tmp_path / "outputs",
        rq_worker_count=3,
        ffmpeg_max_workers=3,
    )
    settings.ensure_directories()
    assert settings.sqlite_path.parent.exists()
    assert settings.sources_dir.exists()
    assert settings.outputs_dir.exists()
    assert settings.effective_ffmpeg_workers >= 1


def test_job_status_contains_required_lifecycle_states():
    assert JobStatus.QUEUED == "queued"
    assert JobStatus.COMPLETED == "completed"
    assert JobStatus.FAILED == "failed"
    assert Platform.YOUTUBE == "youtube"
    assert Platform.INSTAGRAM == "instagram"
    assert Platform.FACEBOOK == "facebook"
