from __future__ import annotations

import subprocess
from concurrent.futures import ProcessPoolExecutor
from dataclasses import dataclass
from pathlib import Path
from typing import Callable


@dataclass(frozen=True)
class RenderTask:
    source_video: Path
    raw_output: Path
    captioned_output: Path
    start_sec: float
    end_sec: float
    ass_path: Path


def escape_ffmpeg_filter_path(path: Path) -> str:
    """Escape a Windows or POSIX file path for FFmpeg's libass filter argument."""
    posix = path.resolve().as_posix()
    return posix.replace(":", r"\:").replace("'", r"\'")


def build_vertical_filter_complex() -> str:
    """Build 9:16 (1080x1920) blurred-background filtergraph with zero black bars."""
    return (
        "[0:v]split=2[bg][fg];"
        "[bg]scale=1080:1920:force_original_aspect_ratio=increase,"
        "crop=1080:1920,boxblur=20:5[bg_blur];"
        "[fg]scale=1080:1920:force_original_aspect_ratio=decrease[fg_fit];"
        "[bg_blur][fg_fit]overlay=(W-w)/2:(H-h)/2,setsar=1[v]"
    )


def render_clip_pair(
    source_video: Path,
    raw_output: Path,
    captioned_output: Path,
    start_sec: float,
    end_sec: float,
    ass_path: Path,
    threads: int = 2,
    runner: Callable[..., subprocess.CompletedProcess] = subprocess.run,
) -> tuple[Path, Path]:
    """Render both uncaptioned backup (_raw.mp4) and ASS-burned clip (_captioned.mp4)."""
    raw_output.parent.mkdir(parents=True, exist_ok=True)
    captioned_output.parent.mkdir(parents=True, exist_ok=True)
    duration = max(0.1, end_sec - start_sec)

    raw_cmd = [
        "ffmpeg",
        "-y",
        "-threads",
        str(threads),
        "-ss",
        f"{start_sec:.3f}",
        "-i",
        str(source_video),
        "-t",
        f"{duration:.3f}",
        "-filter_complex",
        build_vertical_filter_complex(),
        "-map",
        "[v]",
        "-map",
        "0:a?",
        "-c:v",
        "libx264",
        "-preset",
        "veryfast",
        "-crf",
        "22",
        "-c:a",
        "aac",
        "-b:a",
        "128k",
        "-movflags",
        "+faststart",
        str(raw_output),
    ]
    runner(raw_cmd, check=True, capture_output=True)

    escaped_ass = escape_ffmpeg_filter_path(ass_path)
    captioned_cmd = [
        "ffmpeg",
        "-y",
        "-threads",
        str(threads),
        "-i",
        str(raw_output),
        "-vf",
        f"ass='{escaped_ass}'",
        "-c:v",
        "libx264",
        "-preset",
        "veryfast",
        "-crf",
        "22",
        "-c:a",
        "copy",
        "-movflags",
        "+faststart",
        str(captioned_output),
    ]
    runner(captioned_cmd, check=True, capture_output=True)
    return raw_output, captioned_output


def _execute_render_task(task: RenderTask) -> tuple[Path, Path]:
    return render_clip_pair(
        source_video=task.source_video,
        raw_output=task.raw_output,
        captioned_output=task.captioned_output,
        start_sec=task.start_sec,
        end_sec=task.end_sec,
        ass_path=task.ass_path,
    )


def render_clips_parallel(tasks: list[RenderTask], max_workers: int = 3) -> list[tuple[Path, Path]]:
    """Render multiple clip pairs in parallel across CPU processes without GIL contention."""
    if not tasks:
        return []
    if len(tasks) == 1 or max_workers <= 1:
        return [_execute_render_task(t) for t in tasks]

    workers = min(max_workers, len(tasks))
    with ProcessPoolExecutor(max_workers=workers) as pool:
        return list(pool.map(_execute_render_task, tasks))
