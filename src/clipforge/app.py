from __future__ import annotations

from pathlib import Path
from typing import Any
from urllib.parse import urlencode
from dotenv import set_key
from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse, HTMLResponse, RedirectResponse
from pydantic import BaseModel, Field

from clipforge.config import Settings, load_settings
from clipforge.db import Database
from clipforge.models import JobCreateRequest, JobStatus, Platform
from clipforge.publishers.common import ensure_success, open_http_client
from clipforge.queue import enqueue_publish_job, enqueue_video_job, get_queue, get_redis_connection


STATIC_DIR = Path(__file__).resolve().parent / "static"


class ClipUpdateRequest(BaseModel):
    title: str | None = None
    hashtags: list[str] | None = None


class PublishClipRequest(BaseModel):
    platforms: list[Platform] = Field(min_length=1)


def create_app(
    settings: Settings | None = None,
    redis_conn: Any = None,
    env_file_path: Path | None = None,
    oauth_http_client: Any = None,
) -> FastAPI:
    cfg = settings or load_settings()
    cfg.ensure_directories()
    db = Database(cfg.sqlite_path)
    db.init_schema()

    def _get_queue():
        conn = redis_conn if redis_conn is not None else get_redis_connection(cfg.redis_url)
        return get_queue(connection=conn)

    app = FastAPI(title="ClipForge Local Studio", version="2.0.0")
    app.state.settings = cfg
    app.state.db = db

    @app.get("/", response_class=HTMLResponse)
    def serve_ui() -> HTMLResponse:
        index_file = STATIC_DIR / "index.html"
        if not index_file.exists():
            raise HTTPException(status_code=404, detail="UI not found")
        return HTMLResponse(index_file.read_text(encoding="utf-8"))

    @app.get("/api/health")
    def health() -> dict[str, Any]:
        redis_ok = False
        try:
            conn = redis_conn if redis_conn is not None else get_redis_connection(cfg.redis_url)
            redis_ok = bool(conn.ping())
        except Exception:
            redis_ok = False
        return {
            "status": "ok",
            "redis_connected": redis_ok,
            "rq_workers": cfg.rq_worker_count,
            "ffmpeg_workers": cfg.effective_ffmpeg_workers,
            "configured": {
                "groq": bool(cfg.groq_api_key),
                "youtube": bool(cfg.google_client_id and cfg.youtube_refresh_token),
                "instagram": bool(cfg.instagram_account_id and cfg.meta_page_access_token),
                "facebook": bool(cfg.facebook_page_id and cfg.meta_page_access_token),
            },
        }

    def _enqueue_or_503(job_id: str) -> None:
        try:
            enqueue_video_job(job_id, queue=_get_queue())
        except Exception as exc:
            db.update_job(job_id, status=JobStatus.FAILED, error=f"Redis/RQ unavailable: {exc}")
            raise HTTPException(status_code=503, detail=f"Redis/RQ unavailable: {exc}") from exc

    @app.post("/api/jobs", status_code=201)
    def submit_job(payload: JobCreateRequest) -> dict[str, Any]:
        job_id = db.create_job(
            youtube_url=payload.youtube_url,
            clip_mode=payload.clip_mode,
            clip_duration=payload.clip_duration,
            part_label_format=payload.part_label_format,
            subtitle_style=payload.subtitle_style,
            platforms=payload.platforms,
            add_title_overlay=payload.add_title_overlay,
            custom_title=payload.custom_title,
            custom_hashtags=payload.custom_hashtags,
            auto_publish=payload.auto_publish,
        )
        _enqueue_or_503(job_id)
        job = db.get_job(job_id)
        assert job is not None
        job["clips"] = []
        return job

    @app.get("/api/jobs")
    def list_jobs() -> dict[str, Any]:
        jobs = db.list_jobs(limit=50)
        for job in jobs:
            job["clips"] = db.list_clips(job["id"])
        return {"jobs": jobs}

    @app.get("/api/jobs/{job_id}")
    def get_job(job_id: str) -> dict[str, Any]:
        job = db.get_job(job_id)
        if not job:
            raise HTTPException(status_code=404, detail="Job not found")
        job["clips"] = db.list_clips(job_id)
        job["publish_logs"] = db.list_publish_logs(job_id=job_id)
        return job

    @app.post("/api/jobs/{job_id}/cancel")
    def cancel_job(job_id: str) -> dict[str, Any]:
        job = db.get_job(job_id)
        if not job:
            raise HTTPException(status_code=404, detail="Job not found")
        if job["status"] in {JobStatus.COMPLETED, JobStatus.FAILED}:
            raise HTTPException(status_code=409, detail=f"Cannot cancel job in '{job['status']}' state")
        db.update_job(job_id, status=JobStatus.CANCELLED)
        updated = db.get_job(job_id)
        assert updated is not None
        return updated

    @app.post("/api/jobs/{job_id}/retry")
    def retry_job(job_id: str) -> dict[str, Any]:
        job = db.get_job(job_id)
        if not job:
            raise HTTPException(status_code=404, detail="Job not found")
        db.update_job(job_id, status=JobStatus.QUEUED, progress=0, error=None)
        _enqueue_or_503(job_id)
        updated = db.get_job(job_id)
        assert updated is not None
        return updated

    @app.patch("/api/clips/{clip_id}")
    def update_clip_metadata(clip_id: str, payload: ClipUpdateRequest) -> dict[str, Any]:
        updated = db.update_clip(clip_id, title=payload.title, hashtags=payload.hashtags)
        if not updated:
            raise HTTPException(status_code=404, detail="Clip not found")
        return updated

    @app.post("/api/clips/{clip_id}/publish")
    def publish_clip(clip_id: str, payload: PublishClipRequest) -> dict[str, Any]:
        clip = db.get_clip(clip_id)
        if not clip:
            raise HTTPException(status_code=404, detail="Clip not found")
        enqueue_publish_job(clip_id, [str(p) for p in payload.platforms], queue=_get_queue())
        return {"queued": True, "clip_id": clip_id, "platforms": [str(p) for p in payload.platforms]}

    @app.get("/api/publish-logs")
    def list_publish_logs() -> dict[str, Any]:
        return {"logs": db.list_publish_logs(limit=100)}

    @app.get("/api/media/{clip_id}/{variant}")
    def download_clip_media(clip_id: str, variant: str) -> FileResponse:
        clip = db.get_clip(clip_id)
        if not clip:
            raise HTTPException(status_code=404, detail="Clip not found")
        if variant not in {"captioned", "raw"}:
            raise HTTPException(status_code=400, detail="Variant must be 'captioned' or 'raw'")
        file_path = Path(clip["captioned_path"] if variant == "captioned" else clip["raw_path"]).resolve()
        outputs_root = cfg.outputs_dir.resolve()
        if outputs_root not in file_path.parents or not file_path.exists():
            raise HTTPException(status_code=404, detail="Media file not found")
        return FileResponse(file_path, media_type="video/mp4", filename=file_path.name)

    @app.get("/accounts/youtube/auth")
    def youtube_oauth_start() -> RedirectResponse:
        if not cfg.google_client_id:
            raise HTTPException(status_code=400, detail="GOOGLE_CLIENT_ID not configured")
        params = urlencode(
            {
                "client_id": cfg.google_client_id,
                "redirect_uri": cfg.google_redirect_uri,
                "response_type": "code",
                "scope": "https://www.googleapis.com/auth/youtube.upload",
                "access_type": "offline",
                "prompt": "consent",
            }
        )
        return RedirectResponse(url=f"https://accounts.google.com/o/oauth2/v2/auth?{params}")

    @app.get("/accounts/youtube/callback")
    def youtube_oauth_callback(code: str | None = None, error: str | None = None) -> RedirectResponse:
        if error or not code:
            raise HTTPException(status_code=400, detail=f"YouTube OAuth error: {error or 'missing code'}")
        with open_http_client(oauth_http_client, timeout=30.0) as client:
            resp = client.post(
                "https://oauth2.googleapis.com/token",
                data={
                    "code": code,
                    "client_id": cfg.google_client_id,
                    "client_secret": cfg.google_client_secret,
                    "redirect_uri": cfg.google_redirect_uri,
                    "grant_type": "authorization_code",
                },
            )
        data = ensure_success(resp, "YouTube OAuth code exchange")
        refresh_token = data.get("refresh_token")
        if refresh_token:
            target_env = env_file_path or Path(".env")
            if target_env.exists():
                set_key(str(target_env), "YOUTUBE_REFRESH_TOKEN", str(refresh_token), quote_mode="never")
            cfg.youtube_refresh_token = str(refresh_token)
            load_settings.cache_clear()
        return RedirectResponse(url="/?youtube_connected=1")

    return app


app = create_app()
