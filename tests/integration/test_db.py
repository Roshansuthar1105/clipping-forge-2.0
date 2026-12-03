from pathlib import Path

from clipforge.db import Database
from clipforge.models import ClipMode, JobStatus, Platform, SubtitleStyle


def test_database_job_lifecycle(tmp_path: Path):
    db = Database(tmp_path / "clipforge.db")
    db.init_schema()

    job_id = db.create_job(
        youtube_url="https://www.youtube.com/watch?v=test123",
        clip_mode=ClipMode.EQUAL_SPLIT,
        clip_duration=60,
        subtitle_style=SubtitleStyle.YELLOW_BOLD,
        platforms=[Platform.YOUTUBE, Platform.INSTAGRAM],
    )
    job = db.get_job(job_id)
    assert job is not None
    assert job["status"] == JobStatus.QUEUED
    assert job["progress"] == 0
    assert job["platforms"] == ["youtube", "instagram"]

    db.update_job(
        job_id,
        status=JobStatus.RENDERING,
        progress=65,
        video_id="test123",
        video_title="Sample Hindi Video",
    )
    updated = db.get_job(job_id)
    assert updated["status"] == JobStatus.RENDERING
    assert updated["progress"] == 65
    assert updated["video_id"] == "test123"

    jobs = db.list_jobs()
    assert len(jobs) == 1
    assert jobs[0]["id"] == job_id


def test_database_clips_and_publish_logs(tmp_path: Path):
    db = Database(tmp_path / "clipforge.db")
    db.init_schema()
    job_id = db.create_job(youtube_url="https://youtu.be/abc")

    clip_id = db.add_clip(
        job_id=job_id,
        part_index=1,
        total_parts=3,
        part_label="Part 1/3",
        title="Mazedar Clip",
        hashtags=["#shorts", "#hindi"],
        start_sec=0.0,
        end_sec=60.0,
        raw_path="outputs/abc/part1_raw.mp4",
        captioned_path="outputs/abc/part1_captioned.mp4",
    )
    clips = db.list_clips(job_id)
    assert len(clips) == 1
    assert clips[0]["id"] == clip_id
    assert clips[0]["hashtags"] == ["#shorts", "#hindi"]

    log_id = db.add_publish_log(
        job_id=job_id,
        clip_id=clip_id,
        platform=Platform.YOUTUBE,
        status="published",
        post_url="https://youtube.com/shorts/xyz",
    )
    logs = db.list_publish_logs(job_id=job_id)
    assert len(logs) == 1
    assert logs[0]["id"] == log_id
    assert logs[0]["post_url"] == "https://youtube.com/shorts/xyz"
