from pathlib import Path
from fastapi.testclient import TestClient
import fakeredis

from clipforge.app import create_app
from clipforge.config import Settings


def test_api_submit_list_cancel_retry_and_ui(tmp_path: Path):
    settings = Settings(
        sqlite_path=tmp_path / "clipforge.db",
        sources_dir=tmp_path / "sources",
        outputs_dir=tmp_path / "outputs",
    )
    redis_conn = fakeredis.FakeStrictRedis()
    app = create_app(settings=settings, redis_conn=redis_conn)
    client = TestClient(app)

    # Serves modern UI
    ui_resp = client.get("/")
    assert ui_resp.status_code == 200
    assert "ClipForge" in ui_resp.text

    # Health endpoint
    health = client.get("/api/health")
    assert health.status_code == 200
    assert health.json()["status"] == "ok"

    # Submit job returns immediately with queued status
    create_resp = client.post(
        "/api/jobs",
        json={
            "youtube_url": "https://www.youtube.com/watch?v=dQw4w9WgXcQ",
            "clip_mode": "equal_split",
            "clip_duration": 60,
            "subtitle_style": "yellow_bold",
            "platforms": ["youtube"],
        },
    )
    assert create_resp.status_code == 201
    job = create_resp.json()
    assert job["status"] == "queued"
    job_id = job["id"]

    # List jobs
    list_resp = client.get("/api/jobs")
    assert list_resp.status_code == 200
    assert len(list_resp.json()["jobs"]) == 1

    # Cancel job
    cancel_resp = client.post(f"/api/jobs/{job_id}/cancel")
    assert cancel_resp.status_code == 200
    assert cancel_resp.json()["status"] == "cancelled"

    # Retry job
    retry_resp = client.post(f"/api/jobs/{job_id}/retry")
    assert retry_resp.status_code == 200
    assert retry_resp.json()["status"] == "queued"

    # Detail endpoint & 404 check
    detail_resp = client.get(f"/api/jobs/{job_id}")
    assert detail_resp.status_code == 200
    assert detail_resp.json()["id"] == job_id
    assert client.get("/api/jobs/nonexistent").status_code == 404

    # Add a clip and test update, publish queue, publish-logs, and media download
    raw_file = settings.outputs_dir / "vid" / "part1_raw.mp4"
    cap_file = settings.outputs_dir / "vid" / "part1_cap.mp4"
    raw_file.parent.mkdir(parents=True, exist_ok=True)
    raw_file.write_bytes(b"raw-bytes")
    cap_file.write_bytes(b"cap-bytes")

    clip_id = app.state.db.add_clip(
        job_id=job_id,
        part_index=1,
        total_parts=1,
        part_label="Part 1/1",
        title="Initial",
        hashtags=["#a"],
        start_sec=0.0,
        end_sec=60.0,
        raw_path=str(raw_file),
        captioned_path=str(cap_file),
    )

    patch_resp = client.patch(
        f"/api/clips/{clip_id}",
        json={"title": "Edited Title", "hashtags": ["#hindi", "#shorts"]},
    )
    assert patch_resp.status_code == 200
    assert patch_resp.json()["title"] == "Edited Title"

    pub_resp = client.post(f"/api/clips/{clip_id}/publish", json={"platforms": ["youtube", "instagram"]})
    assert pub_resp.status_code == 200
    assert pub_resp.json()["queued"] is True

    media_resp = client.get(f"/api/media/{clip_id}/captioned")
    assert media_resp.status_code == 200
    assert media_resp.content == b"cap-bytes"

    logs_resp = client.get("/api/publish-logs")
    assert logs_resp.status_code == 200
    assert "logs" in logs_resp.json()

    # Completed jobs cannot be cancelled (returns 409)
    app.state.db.update_job(job_id, status="completed", progress=100)
    completed_cancel = client.post(f"/api/jobs/{job_id}/cancel")
    assert completed_cancel.status_code == 409


def test_api_returns_503_and_marks_failed_when_redis_unavailable(tmp_path: Path):
    class BrokenRedis:
        def ping(self):
            raise ConnectionError("Redis down")

        def pipeline(self, *args, **kwargs):
            raise ConnectionError("Redis down")

    settings = Settings(
        sqlite_path=tmp_path / "clipforge.db",
        sources_dir=tmp_path / "sources",
        outputs_dir=tmp_path / "outputs",
    )
    app = create_app(settings=settings, redis_conn=BrokenRedis())
    client = TestClient(app)

    resp = client.post(
        "/api/jobs",
        json={"youtube_url": "https://www.youtube.com/watch?v=dQw4w9WgXcQ"},
    )
    assert resp.status_code == 503
    jobs = app.state.db.list_jobs()
    assert len(jobs) == 1
    assert jobs[0]["status"] == "failed"


def test_youtube_oauth_auth_redirect_and_callback_updates_env(tmp_path: Path):
    import httpx

    env_file = tmp_path / ".env"
    env_file.write_text("YOUTUBE_REFRESH_TOKEN=old_token\n", encoding="utf-8")

    def handler(request: httpx.Request) -> httpx.Response:
        assert str(request.url) == "https://oauth2.googleapis.com/token"
        return httpx.Response(
            200,
            json={"access_token": "new_acc", "refresh_token": "1//fresh_refresh_tok"},
        )

    settings = Settings(
        sqlite_path=tmp_path / "clipforge.db",
        sources_dir=tmp_path / "sources",
        outputs_dir=tmp_path / "outputs",
        google_client_id="cid-123",
        google_client_secret="csec-456",
        google_redirect_uri="http://localhost:8000/accounts/youtube/callback",
    )
    app = create_app(
        settings=settings,
        redis_conn=fakeredis.FakeStrictRedis(),
        env_file_path=env_file,
        oauth_http_client=httpx.Client(transport=httpx.MockTransport(handler)),
    )
    client = TestClient(app)

    auth_resp = client.get("/accounts/youtube/auth", follow_redirects=False)
    assert auth_resp.status_code in (302, 307)
    loc = auth_resp.headers["location"]
    assert "accounts.google.com/o/oauth2/v2/auth" in loc
    assert "cid-123" in loc

    cb_resp = client.get("/accounts/youtube/callback?code=auth_code_xyz", follow_redirects=False)
    assert cb_resp.status_code in (302, 307)
    assert settings.youtube_refresh_token == "1//fresh_refresh_tok"
    assert "YOUTUBE_REFRESH_TOKEN=1//fresh_refresh_tok" in env_file.read_text(encoding="utf-8")
