from __future__ import annotations

import json
import time
from typing import Any, Callable

from groq import Groq

from clipforge.models import ClipMode, WordTimestamp
from clipforge.rate_limit import call_with_exponential_backoff


def _build_transcript_summary(words: list[WordTimestamp], max_chars: int = 12000) -> str:
    lines: list[str] = []
    bucket_start = 0.0
    bucket_words: list[str] = []
    for w in words:
        if not bucket_words:
            bucket_start = w.start
        bucket_words.append(w.word)
        if w.end - bucket_start >= 10.0 or len(bucket_words) >= 25:
            lines.append(f"[{bucket_start:.1f}s-{w.end:.1f}s] {' '.join(bucket_words)}")
            bucket_words = []
    if bucket_words and words:
        lines.append(f"[{bucket_start:.1f}s-{words[-1].end:.1f}s] {' '.join(bucket_words)}")
    joined = "\n".join(lines)
    return joined[:max_chars]


def _normalize_hashtags(raw_tags: Any) -> list[str]:
    if not isinstance(raw_tags, list):
        return ["#shorts", "#reels", "#hindi"]
    cleaned: list[str] = []
    for tag in raw_tags[:8]:
        s = str(tag).strip().replace(" ", "")
        if s:
            cleaned.append(s if s.startswith("#") else f"#{s}")
    return cleaned or ["#shorts", "#reels"]


def generate_copy_and_highlights(
    words: list[WordTimestamp],
    video_title: str,
    clip_mode: ClipMode,
    clip_duration: int,
    total_duration: float,
    api_key: str,
    model: str = "openai/gpt-oss-120b",
    client: Any = None,
    max_retries: int = 3,
    base_delay: float = 2.0,
    sleep_fn: Callable[[float], None] = time.sleep,
) -> tuple[str, list[str], list[tuple[float, float, str, list[str]]]]:
    """Generate Hinglish viral title, hashtags, and highlight timestamps via Groq LLM."""
    if not api_key and client is None:
        return (
            video_title[:70] or "Viral Clip",
            ["#shorts", "#reels", "#hindi"],
            [(0.0, min(total_duration, float(clip_duration)), video_title[:70] or "Highlight", ["#shorts"])],
        )

    groq_client = client or Groq(api_key=api_key)
    transcript_snippet = _build_transcript_summary(words)
    max_highlights = max(1, min(6, int(max(1.0, total_duration) // clip_duration) or 1))

    if clip_mode == ClipMode.EQUAL_SPLIT:
        prompt = (
            f"Video title: {video_title}\n"
            f"Total duration: {total_duration:.1f}s\n"
            f"Transcript:\n{transcript_snippet}\n\n"
            "Return strict JSON with keys:\n"
            '- "title": short catchy Hinglish title under 65 chars\n'
            '- "hashtags": array of 4-6 relevant hashtags\n'
            '- "highlights": []'
        )
    else:
        prompt = (
            f"Video title: {video_title}\n"
            f"Total duration: {total_duration:.1f}s\n"
            f"Target clip duration: {clip_duration}s\n"
            f"Mode: {clip_mode}\n"
            f"Transcript:\n{transcript_snippet}\n\n"
            "Return strict JSON with keys:\n"
            '- "title": short catchy Hinglish title under 65 chars\n'
            '- "hashtags": array of 4-6 relevant hashtags\n'
            f'- "highlights": array of up to {max_highlights} objects with '
            '{"start": float, "end": float, "title": string, "hashtags": array} '
            f"where each window is close to {clip_duration}s and within [0, {total_duration:.1f}]."
        )

    def _call() -> Any:
        return groq_client.chat.completions.create(
            model=model,
            messages=[
                {
                    "role": "system",
                    "content": "You are a short-form Hinglish social video editor. Reply only with valid JSON.",
                },
                {"role": "user", "content": prompt},
            ],
            response_format={"type": "json_object"},
            temperature=0.3,
        )

    response = call_with_exponential_backoff(
        _call, max_retries=max_retries, base_delay=base_delay, sleep_fn=sleep_fn
    )
    content = response.choices[0].message.content or "{}"
    try:
        data = json.loads(content)
    except json.JSONDecodeError:
        data = {}

    overall_title = str(data.get("title") or video_title or "Viral Clip")[:70]
    overall_tags = _normalize_hashtags(data.get("hashtags"))
    highlights: list[tuple[float, float, str, list[str]]] = []

    for item in data.get("highlights") or []:
        if not isinstance(item, dict):
            continue
        try:
            start = float(item.get("start", 0.0))
            end = float(item.get("end", start + clip_duration))
        except (TypeError, ValueError):
            continue
        item_title = str(item.get("title") or overall_title)[:70]
        item_tags = _normalize_hashtags(item.get("hashtags") or overall_tags)
        highlights.append((start, end, item_title, item_tags))

    return overall_title, overall_tags, highlights
