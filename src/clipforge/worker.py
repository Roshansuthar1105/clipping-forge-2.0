from __future__ import annotations

from pathlib import Path
from typing import Any, Callable

from clipforge.config import Settings, load_settings
from clipforge.copywriter import generate_copy_and_highlights
from clipforge.db import Database
from clipforge.downloader import download_video_sync
from clipforge.models import (
    ClipMode,
    ClipPlan,
    JobStatus,
    PartLabelFormat,
    Platform,
    SubtitleStyle,
    WordTimestamp,
)
from clipforge.publishers import FacebookPublisher, InstagramPublisher, YouTubePublisher
from clipforge.queue import requeue_video_job
from clipforge.rate_limit import RateLimitExceeded
from clipforge.renderer import RenderTask, render_clips_parallel
from clipforge.splitter import plan_equal_splits, plan_highlight_splits
from clipforge.subtitle import generate_ass, group_words_into_blocks, slice_words_for_clip
from clipforge.transcriber import extract_audio, transcribe_audio_with_groq
from clipforge.transliterator import transliterate_devanagari_to_hinglish


def _is_cancelled(db: Database, job_id: str) -> bool:
    job = db.get_job(job_id)
    return bool(job and job["status"] == JobStatus.CANCELLED)


def _transliterate_words(words: list[WordTimestamp]) -> list[WordTimestamp]:
    return [
        WordTimestamp(
            word=transliterate_devanagari_to_hinglish(w.word) or w.word,
            start=w.start,
            end=w.end,
        )
        for w in words
    ]


def _build_publishers(settings: Settings) -> dict[Platform, Any]:
    return {
        Platform.YOUTUBE: YouTubePublisher(
            client_id=settings.google_client_id,
            client_secret=settings.google_client_secret,
            refresh_token=settings.youtube_refresh_token,
        ),
        Platform.INSTAGRAM: InstagramPublisher(
            ig_user_id=settings.instagram_account_id,
            access_token=settings.meta_page_access_token,
            api_version=settings.meta_api_version,
        ),
        Platform.FACEBOOK: FacebookPublisher(
            page_id=settings.facebook_page_id,
            access_token=settings.meta_page_access_token,
            api_version=settings.meta_api_version,
        ),
    }


def publish_clip_task(
    clip_id: str,
    platforms: list[Platform | str],
    settings: Settings | None = None,
    publishers: dict[Platform, Any] | None = None,
) -> None:
    """Publish a rendered captioned clip to selected platforms and record logs."""
    cfg = settings or Settings()
    db = Database(cfg.sqlite_path)
    clip = db.get_clip(clip_id)
    if not clip:
        return

    video_path = Path(clip["captioned_path"])
    caption = f"{clip['title']} {clip['part_label']} {' '.join(clip['hashtags'])}".strip()
    pub_map = publishers or _build_publishers(cfg)

    for raw_platform in platforms:
        platform = Platform(raw_platform)
        publisher = pub_map.get(platform)
        if publisher is None:
            db.add_publish_log(
                clip["job_id"], clip_id, platform, "failed", error="Publisher not configured"
            )
            continue
        try:
            if platform == Platform.YOUTUBE:
                url = publisher.publish(
                    video_path,
                    title=f"{clip['title']} ({clip['part_label']})",
                    description=caption,
                    tags=clip["hashtags"],
                )
            else:
                url = publisher.publish(video_path, caption)
            db.add_publish_log(clip["job_id"], clip_id, platform, "published", post_url=url)
        except Exception as exc:
            db.add_publish_log(clip["job_id"], clip_id, platform, "failed", error=str(exc))


def _build_clip_plans(
    job: dict[str, Any],
    duration_sec: float,
    overall_title: str,
    overall_tags: list[str],
    highlights: list[tuple[float, float, str, list[str]]],
) -> list[ClipPlan]:
    clip_mode = ClipMode(job["clip_mode"])
    label_fmt = PartLabelFormat(job["part_label_format"])
    chosen_title = job["custom_title"] or overall_title
    chosen_tags = job["custom_hashtags"] or overall_tags

    if clip_mode == ClipMode.EQUAL_SPLIT:
        return plan_equal_splits(
            total_duration=duration_sec,
            clip_duration=job["clip_duration"],
            label_format=label_fmt,
            base_title=chosen_title,
            hashtags=chosen_tags,
        )

    plans = plan_highlight_splits(
        segments=highlights,
        total_duration=duration_sec,
        clip_duration=job["clip_duration"],
        label_format=label_fmt,
    )
    if not (job["custom_title"] or job["custom_hashtags"]):
        return plans
    return [
        ClipPlan(
            part_index=p.part_index,
            total_parts=p.total_parts,
            start=p.start,
            end=p.end,
            part_label=p.part_label,
            title=job["custom_title"] or p.title,
            hashtags=job["custom_hashtags"] or p.hashtags,
        )
        for p in plans
    ]


def _prepare_render_tasks(
    plans: list[ClipPlan],
    hinglish_words: list[WordTimestamp],
    source_video: Path,
    output_dir: Path,
    style: SubtitleStyle,
    add_title_overlay: bool,
) -> list[RenderTask]:
    output_dir.mkdir(parents=True, exist_ok=True)
    tasks: list[RenderTask] = []
    for plan in plans:
        clip_words = slice_words_for_clip(hinglish_words, plan.start, plan.end)
        blocks = group_words_into_blocks(clip_words, max_words=5, max_chars=84, silence_gap_sec=0.4)
        ass_content = generate_ass(
            blocks=blocks,
            style=style,
            title_overlay=plan.title if add_title_overlay else None,
            part_label=plan.part_label,
            clip_duration=max(0.1, plan.end - plan.start),
        )
        ass_path = output_dir / f"part_{plan.part_index}.ass"
        ass_path.write_text(ass_content, encoding="utf-8")

        tasks.append(
            RenderTask(
                source_video=source_video,
                raw_output=output_dir / f"part_{plan.part_index}_raw.mp4",
                captioned_output=output_dir / f"part_{plan.part_index}_captioned.mp4",
                start_sec=plan.start,
                end_sec=plan.end,
                ass_path=ass_path,
            )
        )
    return tasks


def _persist_and_maybe_publish(
    db: Database,
    cfg: Settings,
    job: dict[str, Any],
    plans: list[ClipPlan],
    rendered_pairs: list[tuple[Path, Path]],
    publishers: dict[Platform, Any] | None,
) -> None:
    clip_ids: list[str] = []
    for plan, (raw_out, cap_out) in zip(plans, rendered_pairs):
        clip_id = db.add_clip(
            job_id=job["id"],
            part_index=plan.part_index,
            total_parts=plan.total_parts,
            part_label=plan.part_label,
            title=plan.title,
            hashtags=plan.hashtags,
            start_sec=plan.start,
            end_sec=plan.end,
            raw_path=str(raw_out),
            captioned_path=str(cap_out),
        )
        clip_ids.append(clip_id)

    if job["auto_publish"] and job["platforms"]:
        db.update_job(job["id"], status=JobStatus.PUBLISHING, progress=90)
        for clip_id in clip_ids:
            publish_clip_task(
                clip_id=clip_id,
                platforms=job["platforms"],
                settings=cfg,
                publishers=publishers,
            )


def process_video_job(
    job_id: str,
    settings: Settings | None = None,
    download_fn: Callable | None = None,
    extract_audio_fn: Callable | None = None,
    transcribe_fn: Callable | None = None,
    copy_fn: Callable | None = None,
    render_fn: Callable | None = None,
    requeue_fn: Callable[[str, float], Any] | None = None,
    publishers: dict[Platform, Any] | None = None,
) -> None:
    """Execute the full ClipForge video pipeline for a single job."""
    cfg = settings or load_settings()
    cfg.ensure_directories()
    db = Database(cfg.sqlite_path)
    job = db.get_job(job_id)
    if not job or _is_cancelled(db, job_id):
        return

    _download = download_fn or download_video_sync
    _extract_audio = extract_audio_fn or extract_audio
    _transcribe = transcribe_fn or transcribe_audio_with_groq
    _copy = copy_fn or generate_copy_and_highlights
    _render = render_fn or render_clips_parallel
    _requeue = requeue_fn or requeue_video_job

    try:
        db.update_job(job_id, status=JobStatus.DOWNLOADING, progress=10, error=None)
        dl_kwargs: dict[str, Any] = {
            "on_progress": lambda pct: db.update_job(job_id, progress=10 + int(pct * 0.2)),
        }
        if cfg.cookies_path.exists():
            dl_kwargs["cookies_path"] = cfg.cookies_path
        dl = _download(
            job["youtube_url"],
            cfg.sources_dir,
            **dl_kwargs,
        )
        if _is_cancelled(db, job_id):
            return

        db.update_job(
            job_id,
            status=JobStatus.TRANSCRIBING,
            progress=35,
            video_id=dl.video_id,
            video_title=dl.title,
        )
        audio_path = cfg.sources_dir / dl.video_id / f"{dl.video_id}.mp3"
        _extract_audio(dl.video_path, audio_path)

        raw_words = _transcribe(
            audio_path,
            api_key=cfg.groq_api_key,
            model=cfg.groq_whisper_model,
        )
        hinglish_words = _transliterate_words(raw_words)
        if _is_cancelled(db, job_id):
            return

        db.update_job(job_id, status=JobStatus.SPLITTING, progress=55)
        duration_sec = dl.duration_sec or (
            hinglish_words[-1].end if hinglish_words else float(job["clip_duration"])
        )
        overall_title, overall_tags, highlights = _copy(
            words=hinglish_words,
            video_title=dl.title,
            clip_mode=ClipMode(job["clip_mode"]),
            clip_duration=job["clip_duration"],
            total_duration=duration_sec,
            api_key=cfg.groq_api_key,
            model=cfg.groq_llm_model,
        )
        plans = _build_clip_plans(job, duration_sec, overall_title, overall_tags, highlights)

        db.update_job(job_id, status=JobStatus.RENDERING, progress=70)
        job_output_dir = cfg.outputs_dir / dl.video_id / job_id
        render_tasks = _prepare_render_tasks(
            plans=plans,
            hinglish_words=hinglish_words,
            source_video=dl.video_path,
            output_dir=job_output_dir,
            style=SubtitleStyle(job["subtitle_style"]),
            add_title_overlay=job["add_title_overlay"],
        )
        rendered_pairs = _render(render_tasks, max_workers=cfg.effective_ffmpeg_workers)
        _persist_and_maybe_publish(db, cfg, job, plans, rendered_pairs, publishers)

        db.update_job(
            job_id,
            status=JobStatus.COMPLETED,
            progress=100,
            output_dir=str(job_output_dir),
            error=None,
        )
    except RateLimitExceeded as exc:
        db.update_job(
            job_id,
            status=JobStatus.QUEUED,
            error=f"Rate limit hit; requeued for {int(exc.retry_after_sec)}s: {exc}",
        )
        _requeue(job_id, exc.retry_after_sec)
    except Exception as exc:
        db.update_job(job_id, status=JobStatus.FAILED, error=str(exc))
