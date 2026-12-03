from __future__ import annotations

import subprocess
import time
from pathlib import Path
from typing import Any, Callable

from groq import Groq

from clipforge.models import WordTimestamp
from clipforge.rate_limit import RateLimitExceeded, call_with_exponential_backoff


__all__ = [
    "RateLimitExceeded",
    "extract_audio",
    "parse_whisper_words",
    "transcribe_audio_with_groq",
]

MAX_GROQ_AUDIO_BYTES = 24 * 1024 * 1024  # Safe margin under Groq's 25 MB upload limit
CHUNK_DURATION_SEC = 1800


def extract_audio(video_path: Path, audio_path: Path) -> Path:
    """Extract compact 16kHz mono MP3 audio from video using FFmpeg."""
    audio_path.parent.mkdir(parents=True, exist_ok=True)
    subprocess.run(
        [
            "ffmpeg",
            "-y",
            "-i",
            str(video_path),
            "-vn",
            "-ac",
            "1",
            "-ar",
            "16000",
            "-b:a",
            "48k",
            str(audio_path),
        ],
        check=True,
        capture_output=True,
    )
    return audio_path


def parse_whisper_words(response_obj: Any) -> list[WordTimestamp]:
    """Normalize Groq Whisper verbose_json word entries into WordTimestamp objects."""
    raw_words = getattr(response_obj, "words", None)
    if raw_words is None and isinstance(response_obj, dict):
        raw_words = response_obj.get("words")
    if not raw_words:
        return []

    parsed: list[WordTimestamp] = []
    for item in raw_words:
        if isinstance(item, dict):
            word = str(item.get("word", "")).strip()
            start = float(item.get("start", 0.0))
            end = float(item.get("end", start))
        else:
            word = str(getattr(item, "word", "")).strip()
            start = float(getattr(item, "start", 0.0))
            end = float(getattr(item, "end", start))
        if word:
            parsed.append(WordTimestamp(word=word, start=max(0.0, start), end=max(start, end)))
    return parsed


def _split_audio_chunks(audio_path: Path, chunk_dir: Path) -> list[tuple[Path, float]]:
    chunk_dir.mkdir(parents=True, exist_ok=True)
    pattern = chunk_dir / "chunk_%03d.mp3"
    subprocess.run(
        [
            "ffmpeg",
            "-y",
            "-i",
            str(audio_path),
            "-f",
            "segment",
            "-segment_time",
            str(CHUNK_DURATION_SEC),
            "-c",
            "copy",
            str(pattern),
        ],
        check=True,
        capture_output=True,
    )
    chunks = sorted(chunk_dir.glob("chunk_*.mp3"))
    return [(chunk, idx * float(CHUNK_DURATION_SEC)) for idx, chunk in enumerate(chunks)]


def _transcribe_single_file(
    client: Any,
    audio_path: Path,
    model: str,
    max_retries: int,
    base_delay: float,
    sleep_fn: Callable[[float], None],
) -> list[WordTimestamp]:
    def _call() -> Any:
        with audio_path.open("rb") as audio_file:
            return client.audio.transcriptions.create(
                file=(audio_path.name, audio_file),
                model=model,
                response_format="verbose_json",
                timestamp_granularities=["word"],
                language="hi",
            )

    response = call_with_exponential_backoff(
        _call, max_retries=max_retries, base_delay=base_delay, sleep_fn=sleep_fn
    )
    return parse_whisper_words(response)


def transcribe_audio_with_groq(
    audio_path: Path,
    api_key: str,
    model: str = "whisper-large-v3-turbo",
    max_retries: int = 3,
    base_delay: float = 2.0,
    client: Any = None,
    sleep_fn: Callable[[float], None] = time.sleep,
) -> list[WordTimestamp]:
    """Transcribe audio using Groq Whisper with word timestamps and 429 exponential backoff."""
    groq_client = client or Groq(api_key=api_key)
    if audio_path.stat().st_size <= MAX_GROQ_AUDIO_BYTES:
        return _transcribe_single_file(
            groq_client, audio_path, model, max_retries, base_delay, sleep_fn
        )

    chunk_dir = audio_path.parent / "audio_chunks"
    all_words: list[WordTimestamp] = []
    for chunk_path, offset in _split_audio_chunks(audio_path, chunk_dir):
        chunk_words = _transcribe_single_file(
            groq_client, chunk_path, model, max_retries, base_delay, sleep_fn
        )
        all_words.extend(
            WordTimestamp(word=w.word, start=w.start + offset, end=w.end + offset)
            for w in chunk_words
        )
    return all_words
