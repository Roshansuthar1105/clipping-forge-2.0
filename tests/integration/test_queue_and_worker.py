from pathlib import Path
import fakeredis
from rq import Queue, SimpleWorker

from clipforge.config import Settings
from clipforge.db import Database
from clipforge.models import ClipMode, JobStatus, PartLabelFormat, Platform, SubtitleStyle, WordTimestamp
from clipforge.rate_limit import RateLimitExceeded
from clipforge.worker import process_video_job, publish_clip_task


def test_rq_worker_requeues_job_on_rate_limit_without_failing(tmp_path: Path, monkeypatch):
    db_path = tmp_path / "clipforge.db"
    db = Database(db_path)
    db.init_schema()
    job_id = db.create_job(youtube_url="https://youtu.be/abc123456")

    settings = Settings(
        sqlite_path=db_path,
        sources_dir=tmp_path / "sources",
        outputs_dir=tmp_path / "outputs",
        groq_api_key="test-key",
    )
    settings.ensure_directories()

    redis_conn = fakeredis.FakeStrictRedis()
    queue = Queue("clipforge", connection=redis_conn)
    requeued: list[tuple[str, float]] = []

    def fake_download(url, sources_dir, on_progress=None, cookies_path=None):
        p = sources_dir / "abc123456" / "abc123456.mp4"
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(b"video")
        from clipforge.downloader import DownloadResult
        return DownloadResult(video_id="abc123456", title="Test", duration_sec=60.0, video_path=p)

    def fake_extract_audio(v, a):
        a.parent.mkdir(parents=True, exist_ok=True)
        a.write_bytes(b"audio")
        return a

    def fake_transcribe(*args, **kwargs):
        raise RateLimitExceeded("429 TPM", retry_after_sec=15.0)

    def fake_enqueue_delayed(job_id_arg, delay_sec):
        requeued.append((job_id_arg, delay_sec))

    process_video_job(
        job_id,
        settings=settings,
        download_fn=fake_download,
        extract_audio_fn=fake_extract_audio,
        transcribe_fn=fake_transcribe,
        requeue_fn=fake_enqueue_delayed,
    )

    job = db.get_job(job_id)
    assert job["status"] == JobStatus.QUEUED
    assert "rate limit" in (job["error"] or "").lower()
    assert requeued == [(job_id, 15.0)]


def test_rq_simple_worker_completes_job_and_records_clips(tmp_path: Path, monkeypatch):
    db_path = tmp_path / "clipforge.db"
    db = Database(db_path)
    db.init_schema()
    job_id = db.create_job(
        youtube_url="https://youtu.be/abc123456",
        clip_mode=ClipMode.EQUAL_SPLIT,
        clip_duration=60,
        part_label_format=PartLabelFormat.PART_OF_TOTAL,
        subtitle_style=SubtitleStyle.YELLOW_BOLD,
    )

    settings = Settings(
        sqlite_path=db_path,
        sources_dir=tmp_path / "sources",
        outputs_dir=tmp_path / "outputs",
        groq_api_key="test-key",
    )
    settings.ensure_directories()

    def fake_download(url, sources_dir, on_progress=None, cookies_path=None):
        p = sources_dir / "abc123456" / "abc123456.mp4"
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(b"video")
        from clipforge.downloader import DownloadResult
        return DownloadResult(video_id="abc123456", title="Test", duration_sec=60.0, video_path=p)

    def fake_extract_audio(v, a):
        a.parent.mkdir(parents=True, exist_ok=True)
        a.write_bytes(b"audio")
        return a

    def fake_transcribe(*args, **kwargs):
        return [WordTimestamp(word="नमस्ते", start=1.0, end=2.0)]

    def fake_copy(*args, **kwargs):
        return "Namaste Viral", ["#shorts"], [(0.0, 60.0, "Namaste Viral", ["#shorts"])]

    def fake_render(tasks, max_workers=1):
        out = []
        for t in tasks:
            t.raw_output.parent.mkdir(parents=True, exist_ok=True)
            t.raw_output.write_bytes(b"raw")
            t.captioned_output.write_bytes(b"cap")
            out.append((t.raw_output, t.captioned_output))
        return out

    monkeypatch.setattr("clipforge.worker.download_video_sync", fake_download)
    monkeypatch.setattr("clipforge.worker.extract_audio", fake_extract_audio)
    monkeypatch.setattr("clipforge.worker.transcribe_audio_with_groq", fake_transcribe)
    monkeypatch.setattr("clipforge.worker.generate_copy_and_highlights", fake_copy)
    monkeypatch.setattr("clipforge.worker.render_clips_parallel", fake_render)

    redis_conn = fakeredis.FakeStrictRedis()
    q = Queue("clipforge", connection=redis_conn)
    q.enqueue(process_video_job, job_id, settings=settings)
    worker = SimpleWorker([q], connection=redis_conn)
    worker.work(burst=True)

    job = db.get_job(job_id)
    assert job["status"] == JobStatus.COMPLETED
    assert job["progress"] == 100
    clips = db.list_clips(job_id)
    assert len(clips) == 1
    assert clips[0]["part_label"] == "Part 1/1"
    assert Path(clips[0]["raw_path"]).exists()
    assert Path(clips[0]["captioned_path"]).exists()


def test_publish_clip_task_logs_results_for_each_platform(tmp_path: Path):
    db_path = tmp_path / "clipforge.db"
    db = Database(db_path)
    db.init_schema()
    job_id = db.create_job(youtube_url="https://youtu.be/abc123456")
    raw_p = tmp_path / "raw.mp4"
    cap_p = tmp_path / "cap.mp4"
    raw_p.write_bytes(b"raw")
    cap_p.write_bytes(b"cap")
    clip_id = db.add_clip(
        job_id=job_id,
        part_index=1,
        total_parts=1,
        part_label="Part 1/1",
        title="Clip Title",
        hashtags=["#shorts"],
        start_sec=0.0,
        end_sec=60.0,
        raw_path=str(raw_p),
        captioned_path=str(cap_p),
    )

    settings = Settings(sqlite_path=db_path, sources_dir=tmp_path, outputs_dir=tmp_path)

    class FakePub:
        def __init__(self, url):
            self.url = url

        def publish(self, *args, **kwargs):
            return self.url

    publish_clip_task(
        clip_id=clip_id,
        platforms=[Platform.YOUTUBE, Platform.INSTAGRAM, Platform.FACEBOOK],
        settings=settings,
        publishers={
            Platform.YOUTUBE: FakePub("https://youtube.com/shorts/1"),
            Platform.INSTAGRAM: FakePub("https://instagram.com/reel/2"),
            Platform.FACEBOOK: FakePub("https://facebook.com/reel/3"),
        },
    )

    logs = db.list_publish_logs(job_id=job_id)
    assert len(logs) == 3
    assert {l["platform"] for l in logs} == {"youtube", "instagram", "facebook"}
    assert all(l["status"] == "published" for l in logs)


def test_auto_highlight_applies_custom_hashtags_even_without_custom_title(tmp_path: Path, monkeypatch):
    db_path = tmp_path / "clipforge.db"
    db = Database(db_path)
    db.init_schema()
    job_id = db.create_job(
        youtube_url="https://youtu.be/abc123456",
        clip_mode=ClipMode.AUTO_HIGHLIGHT,
        clip_duration=60,
        custom_hashtags=["#mycustomtag"],
    )
    settings = Settings(
        sqlite_path=db_path,
        sources_dir=tmp_path / "sources",
        outputs_dir=tmp_path / "outputs",
        groq_api_key="test-key",
    )

    from clipforge.downloader import DownloadResult

    monkeypatch.setattr(
        "clipforge.worker.download_video_sync",
        lambda url, src_dir, **kw: DownloadResult("abc123456", "Vid", 90.0, src_dir / "v.mp4"),
    )
    monkeypatch.setattr("clipforge.worker.extract_audio", lambda v, a: a)
    monkeypatch.setattr(
        "clipforge.worker.transcribe_audio_with_groq",
        lambda *a, **kw: [WordTimestamp(word="Hello", start=1.0, end=2.0)],
    )
    monkeypatch.setattr(
        "clipforge.worker.generate_copy_and_highlights",
        lambda *a, **kw: ("LLM Title", ["#llm"], [(0.0, 60.0, "LLM Clip", ["#llm"])]),
    )
    monkeypatch.setattr(
        "clipforge.worker.render_clips_parallel",
        lambda tasks, **kw: [(t.raw_output, t.captioned_output) for t in tasks],
    )

    process_video_job(job_id, settings=settings)
    clips = db.list_clips(job_id)
    assert len(clips) == 1
    assert clips[0]["title"] == "LLM Clip"
    assert clips[0]["hashtags"] == ["#mycustomtag"]
