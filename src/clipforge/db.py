from __future__ import annotations

import json
import sqlite3
import uuid
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterator

from clipforge.models import ClipMode, JobStatus, PartLabelFormat, Platform, SubtitleStyle


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


class Database:
    """Thread-safe SQLite store for ClipForge jobs, clips, and publish logs."""

    def __init__(self, db_path: Path) -> None:
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)

    @contextmanager
    def _connect(self) -> Iterator[sqlite3.Connection]:
        conn = sqlite3.connect(self.db_path, timeout=30.0, check_same_thread=False)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL;")
        conn.execute("PRAGMA foreign_keys=ON;")
        try:
            yield conn
            conn.commit()
        finally:
            conn.close()

    def init_schema(self) -> None:
        with self._connect() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS jobs (
                    id TEXT PRIMARY KEY,
                    youtube_url TEXT NOT NULL,
                    video_id TEXT,
                    video_title TEXT,
                    status TEXT NOT NULL,
                    progress INTEGER NOT NULL DEFAULT 0,
                    clip_mode TEXT NOT NULL,
                    clip_duration INTEGER NOT NULL,
                    part_label_format TEXT NOT NULL,
                    subtitle_style TEXT NOT NULL,
                    platforms_json TEXT NOT NULL,
                    add_title_overlay INTEGER NOT NULL DEFAULT 1,
                    custom_title TEXT,
                    custom_hashtags_json TEXT,
                    auto_publish INTEGER NOT NULL DEFAULT 0,
                    output_dir TEXT,
                    error TEXT,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS clips (
                    id TEXT PRIMARY KEY,
                    job_id TEXT NOT NULL REFERENCES jobs(id) ON DELETE CASCADE,
                    part_index INTEGER NOT NULL,
                    total_parts INTEGER NOT NULL,
                    part_label TEXT NOT NULL,
                    title TEXT NOT NULL,
                    hashtags_json TEXT NOT NULL,
                    start_sec REAL NOT NULL,
                    end_sec REAL NOT NULL,
                    raw_path TEXT NOT NULL,
                    captioned_path TEXT NOT NULL,
                    created_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS publish_logs (
                    id TEXT PRIMARY KEY,
                    job_id TEXT NOT NULL REFERENCES jobs(id) ON DELETE CASCADE,
                    clip_id TEXT NOT NULL REFERENCES clips(id) ON DELETE CASCADE,
                    platform TEXT NOT NULL,
                    status TEXT NOT NULL,
                    post_url TEXT,
                    error TEXT,
                    created_at TEXT NOT NULL
                );
                """
            )

    def create_job(
        self,
        youtube_url: str,
        clip_mode: ClipMode = ClipMode.AUTO_HIGHLIGHT,
        clip_duration: int = 60,
        part_label_format: PartLabelFormat = PartLabelFormat.PART_OF_TOTAL,
        subtitle_style: SubtitleStyle = SubtitleStyle.YELLOW_BOLD,
        platforms: list[Platform] | None = None,
        add_title_overlay: bool = True,
        custom_title: str | None = None,
        custom_hashtags: list[str] | None = None,
        auto_publish: bool = False,
    ) -> str:
        job_id = uuid.uuid4().hex[:12]
        now = _utc_now()
        platform_values = [str(p) for p in (platforms or [])]
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO jobs (
                    id, youtube_url, status, progress, clip_mode, clip_duration,
                    part_label_format, subtitle_style, platforms_json,
                    add_title_overlay, custom_title, custom_hashtags_json,
                    auto_publish, created_at, updated_at
                ) VALUES (?, ?, ?, 0, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    job_id,
                    youtube_url,
                    str(JobStatus.QUEUED),
                    str(clip_mode),
                    clip_duration,
                    str(part_label_format),
                    str(subtitle_style),
                    json.dumps(platform_values),
                    int(add_title_overlay),
                    custom_title,
                    json.dumps(custom_hashtags) if custom_hashtags is not None else None,
                    int(auto_publish),
                    now,
                    now,
                ),
            )
        return job_id

    def update_job(self, job_id: str, **fields: Any) -> None:
        if not fields:
            return
        allowed = {
            "status",
            "progress",
            "video_id",
            "video_title",
            "output_dir",
            "error",
            "custom_title",
        }
        updates: dict[str, Any] = {}
        for key, value in fields.items():
            if key in allowed:
                updates[key] = str(value) if key == "status" else value
        if not updates:
            return
        updates["updated_at"] = _utc_now()
        assignments = ", ".join(f"{col} = ?" for col in updates)
        values = [*updates.values(), job_id]
        with self._connect() as conn:
            conn.execute(f"UPDATE jobs SET {assignments} WHERE id = ?", values)

    def get_job(self, job_id: str) -> dict[str, Any] | None:
        with self._connect() as conn:
            row = conn.execute("SELECT * FROM jobs WHERE id = ?", (job_id,)).fetchone()
        return self._row_to_job(row) if row else None

    def list_jobs(self, limit: int = 50) -> list[dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM jobs ORDER BY created_at DESC LIMIT ?", (limit,)
            ).fetchall()
        return [self._row_to_job(row) for row in rows]

    def add_clip(
        self,
        job_id: str,
        part_index: int,
        total_parts: int,
        part_label: str,
        title: str,
        hashtags: list[str],
        start_sec: float,
        end_sec: float,
        raw_path: str,
        captioned_path: str,
    ) -> str:
        clip_id = uuid.uuid4().hex[:12]
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO clips (
                    id, job_id, part_index, total_parts, part_label, title,
                    hashtags_json, start_sec, end_sec, raw_path, captioned_path, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    clip_id,
                    job_id,
                    part_index,
                    total_parts,
                    part_label,
                    title,
                    json.dumps(hashtags),
                    start_sec,
                    end_sec,
                    raw_path,
                    captioned_path,
                    _utc_now(),
                ),
            )
        return clip_id

    def get_clip(self, clip_id: str) -> dict[str, Any] | None:
        with self._connect() as conn:
            row = conn.execute("SELECT * FROM clips WHERE id = ?", (clip_id,)).fetchone()
        return self._row_to_clip(row) if row else None

    def update_clip(
        self,
        clip_id: str,
        title: str | None = None,
        hashtags: list[str] | None = None,
    ) -> dict[str, Any] | None:
        with self._connect() as conn:
            if title is not None:
                conn.execute("UPDATE clips SET title = ? WHERE id = ?", (title.strip(), clip_id))
            if hashtags is not None:
                conn.execute(
                    "UPDATE clips SET hashtags_json = ? WHERE id = ?",
                    (json.dumps(hashtags), clip_id),
                )
        return self.get_clip(clip_id)

    def list_clips(self, job_id: str) -> list[dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM clips WHERE job_id = ? ORDER BY part_index ASC", (job_id,)
            ).fetchall()
        return [self._row_to_clip(row) for row in rows]

    def add_publish_log(
        self,
        job_id: str,
        clip_id: str,
        platform: Platform | str,
        status: str,
        post_url: str | None = None,
        error: str | None = None,
    ) -> str:
        log_id = uuid.uuid4().hex[:12]
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO publish_logs (
                    id, job_id, clip_id, platform, status, post_url, error, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (log_id, job_id, clip_id, str(platform), status, post_url, error, _utc_now()),
            )
        return log_id

    def list_publish_logs(
        self, job_id: str | None = None, limit: int = 100
    ) -> list[dict[str, Any]]:
        with self._connect() as conn:
            if job_id:
                rows = conn.execute(
                    "SELECT * FROM publish_logs WHERE job_id = ? ORDER BY created_at DESC LIMIT ?",
                    (job_id, limit),
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT * FROM publish_logs ORDER BY created_at DESC LIMIT ?", (limit,)
                ).fetchall()
        return [dict(row) for row in rows]

    @staticmethod
    def _row_to_job(row: sqlite3.Row) -> dict[str, Any]:
        data = dict(row)
        data["platforms"] = json.loads(data.pop("platforms_json"))
        raw_tags = data.pop("custom_hashtags_json")
        data["custom_hashtags"] = json.loads(raw_tags) if raw_tags else None
        data["add_title_overlay"] = bool(data["add_title_overlay"])
        data["auto_publish"] = bool(data["auto_publish"])
        return data

    @staticmethod
    def _row_to_clip(row: sqlite3.Row) -> dict[str, Any]:
        data = dict(row)
        data["hashtags"] = json.loads(data.pop("hashtags_json"))
        return data
