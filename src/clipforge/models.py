from __future__ import annotations

import re
from dataclasses import dataclass, field
from enum import StrEnum
from pydantic import BaseModel, Field, field_validator


YOUTUBE_URL_PATTERN = re.compile(
    r"^https?://(www\.|m\.)?(youtube\.com/(watch\?v=|shorts/|live/)|youtu\.be/)[\w\-]+"
)


class JobStatus(StrEnum):
    QUEUED = "queued"
    DOWNLOADING = "downloading"
    TRANSCRIBING = "transcribing"
    SPLITTING = "splitting"
    RENDERING = "rendering"
    PUBLISHING = "publishing"
    COMPLETED = "completed"
    FAILED = "failed"
    CANCELLED = "cancelled"


class ClipMode(StrEnum):
    AUTO_HIGHLIGHT = "auto_highlight"
    EQUAL_SPLIT = "equal_split"


class SubtitleStyle(StrEnum):
    YELLOW_BOLD = "yellow_bold"
    CYAN_MODERN = "cyan_modern"
    WHITE_MINIMAL = "white_minimal"


class PartLabelFormat(StrEnum):
    PART_OF_TOTAL = "Part {n}/{total}"
    PART_SIMPLE = "Part {n}"
    PART_DASH = "PART - {n}"


class Platform(StrEnum):
    YOUTUBE = "youtube"
    INSTAGRAM = "instagram"
    FACEBOOK = "facebook"


@dataclass(frozen=True)
class WordTimestamp:
    """Single word timing from Groq Whisper."""

    word: str
    start: float
    end: float


@dataclass(frozen=True)
class SubtitleBlock:
    """Grouped subtitle phrase bounded by silence gaps and line length."""

    start: float
    end: float
    text: str
    words: list[WordTimestamp] = field(default_factory=list)


@dataclass(frozen=True)
class ClipPlan:
    """Planned clip slice with timing, part label, and metadata."""

    part_index: int
    total_parts: int
    start: float
    end: float
    part_label: str
    title: str
    hashtags: list[str] = field(default_factory=list)


class JobCreateRequest(BaseModel):
    """API payload for submitting a YouTube URL into the processing queue."""

    youtube_url: str
    clip_mode: ClipMode = ClipMode.AUTO_HIGHLIGHT
    clip_duration: int = Field(default=60, ge=10, le=300)
    part_label_format: PartLabelFormat = PartLabelFormat.PART_OF_TOTAL
    subtitle_style: SubtitleStyle = SubtitleStyle.YELLOW_BOLD
    platforms: list[Platform] = Field(default_factory=list)
    add_title_overlay: bool = True
    custom_title: str | None = None
    custom_hashtags: list[str] | None = None
    auto_publish: bool = False

    @field_validator("youtube_url")
    @classmethod
    def validate_youtube_url(cls, value: str) -> str:
        cleaned = value.strip()
        if not YOUTUBE_URL_PATTERN.match(cleaned):
            raise ValueError("Must be a valid YouTube video or Shorts URL")
        return cleaned
