from __future__ import annotations

from dataclasses import dataclass

from clipforge.models import SubtitleBlock, SubtitleStyle, WordTimestamp


@dataclass(frozen=True)
class _StyleSpec:
    primary_colour: str
    outline_colour: str
    back_colour: str
    bold: int
    font_size: int
    outline: float
    shadow: float
    margin_v: int


# ASS color format is &HAABBGGRR (alpha, blue, green, red)
_STYLE_PRESETS: dict[SubtitleStyle, _StyleSpec] = {
    SubtitleStyle.YELLOW_BOLD: _StyleSpec(
        primary_colour="&H0000D7FF",  # Bright gold-yellow
        outline_colour="&H00000000",
        back_colour="&H80000000",
        bold=-1,
        font_size=68,
        outline=4.0,
        shadow=1.5,
        margin_v=360,
    ),
    SubtitleStyle.CYAN_MODERN: _StyleSpec(
        primary_colour="&H00FFFF00",  # Cyan
        outline_colour="&H00141414",
        back_colour="&H90000000",
        bold=-1,
        font_size=68,
        outline=3.5,
        shadow=1.0,
        margin_v=360,
    ),
    SubtitleStyle.WHITE_MINIMAL: _StyleSpec(
        primary_colour="&H00FFFFFF",  # Crisp white
        outline_colour="&H00101010",
        back_colour="&H60000000",
        bold=0,
        font_size=68,
        outline=2.5,
        shadow=0.5,
        margin_v=360,
    ),
}


def group_words_into_blocks(
    words: list[WordTimestamp],
    max_words: int = 5,
    max_chars: int = 84,
    silence_gap_sec: float = 0.4,
) -> list[SubtitleBlock]:
    """Group word-level timestamps into subtitle blocks while suppressing silence gaps."""
    cleaned = []
    for w in words:
        text = w.word.strip() if w.word else ""
        if not text:
            continue
        start = max(0.0, w.start)
        end = max(start, w.end)
        cleaned.append(WordTimestamp(word=text, start=start, end=end))
    if not cleaned:
        return []

    blocks: list[SubtitleBlock] = []
    current: list[WordTimestamp] = [cleaned[0]]

    for nxt in cleaned[1:]:
        prev = current[-1]
        gap = nxt.start - prev.end
        candidate_text = " ".join(w.word for w in (*current, nxt))

        should_break = (
            gap > silence_gap_sec
            or len(current) >= max_words
            or len(candidate_text) > max_chars
        )
        if should_break:
            blocks.append(_make_block(current))
            current = [nxt]
        else:
            current.append(nxt)

    if current:
        blocks.append(_make_block(current))
    return blocks


def _make_block(words: list[WordTimestamp]) -> SubtitleBlock:
    return SubtitleBlock(
        start=words[0].start,
        end=words[-1].end,
        text=" ".join(w.word for w in words),
        words=list(words),
    )


def slice_words_for_clip(
    words: list[WordTimestamp],
    clip_start: float,
    clip_end: float,
) -> list[WordTimestamp]:
    """Extract and rebase word timestamps for a clip window [clip_start, clip_end]."""
    clip_len = max(0.0, clip_end - clip_start)
    result: list[WordTimestamp] = []
    for w in words:
        if w.end <= clip_start or w.start >= clip_end:
            continue
        start = max(0.0, w.start - clip_start)
        end = min(clip_len, max(start, w.end - clip_start))
        if end > start:
            result.append(WordTimestamp(word=w.word, start=round(start, 3), end=round(end, 3)))
    return result


def _format_ass_time(seconds: float) -> str:
    total_cs = max(0, round(seconds * 100))
    cs = total_cs % 100
    total_sec = total_cs // 100
    sec = total_sec % 60
    total_min = total_sec // 60
    minute = total_min % 60
    hour = total_min // 60
    return f"{hour}:{minute:02d}:{sec:02d}.{cs:02d}"


def _escape_ass_text(text: str) -> str:
    return text.replace("\\", "\\\\").replace("{", r"\{").replace("}", r"\}").replace("\n", r"\N")


def generate_ass(
    blocks: list[SubtitleBlock],
    style: SubtitleStyle = SubtitleStyle.YELLOW_BOLD,
    title_overlay: str | None = None,
    part_label: str | None = None,
    clip_duration: float | None = None,
) -> str:
    """Render grouped subtitle blocks (and optional title/part overlays) to ASS."""
    spec = _STYLE_PRESETS[style]
    header = "\n".join(
        [
            "[Script Info]",
            "ScriptType: v4.00+",
            "PlayResX: 1080",
            "PlayResY: 1920",
            "WrapStyle: 0",
            "ScaledBorderAndShadow: yes",
            "",
            "[V4+ Styles]",
            "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding",
            (
                f"Style: Subtitle,Nirmala UI,{spec.font_size},{spec.primary_colour},&H000000FF,"
                f"{spec.outline_colour},{spec.back_colour},{spec.bold},0,0,0,100,100,0,0,1,"
                f"{spec.outline},{spec.shadow},2,60,60,{spec.margin_v},1"
            ),
            "Style: TitleBanner,Nirmala UI,52,&H00FFFFFF,&H000000FF,&H00000000,&HB0000000,-1,0,0,0,100,100,0,0,3,3,0,8,60,60,130,1",
            "Style: PartBadge,Nirmala UI,42,&H0000D7FF,&H000000FF,&H00000000,&HC0000000,-1,0,0,0,100,100,0,0,3,2,0,8,60,60,60,1",
            "",
            "[Events]",
            "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text",
        ]
    )

    events: list[str] = []
    overlay_end = clip_duration if clip_duration is not None else (blocks[-1].end if blocks else 60.0)
    end_ts = _format_ass_time(overlay_end)

    if part_label:
        events.append(f"Dialogue: 2,0:00:00.00,{end_ts},PartBadge,,0,0,0,,{_escape_ass_text(part_label)}")
    if title_overlay:
        events.append(f"Dialogue: 2,0:00:00.00,{end_ts},TitleBanner,,0,0,0,,{_escape_ass_text(title_overlay)}")

    for block in blocks:
        start_str = _format_ass_time(block.start)
        end_str = _format_ass_time(block.end)
        events.append(f"Dialogue: 0,{start_str},{end_str},Subtitle,,0,0,0,,{_escape_ass_text(block.text)}")

    return header + "\n" + "\n".join(events) + "\n"
