from __future__ import annotations

import math
from clipforge.models import ClipPlan, PartLabelFormat


def format_part_label(part_index: int, total_parts: int, fmt: PartLabelFormat) -> str:
    return str(fmt).format(n=part_index, total=total_parts)


def plan_equal_splits(
    total_duration: float,
    clip_duration: int,
    label_format: PartLabelFormat,
    base_title: str,
    hashtags: list[str] | None = None,
) -> list[ClipPlan]:
    """Split a video uniformly into parts of clip_duration seconds."""
    if total_duration <= 0:
        return []

    tags = list(hashtags or [])
    if total_duration <= clip_duration:
        return [
            ClipPlan(
                part_index=1,
                total_parts=1,
                start=0.0,
                end=round(total_duration, 3),
                part_label=format_part_label(1, 1, label_format),
                title=base_title,
                hashtags=tags,
            )
        ]

    total_parts = math.ceil(total_duration / clip_duration)
    # Merge tiny (<5s) trailing tail into the previous clip if more than 1 part
    if total_parts > 1 and (total_duration - (total_parts - 1) * clip_duration) < 5.0:
        total_parts -= 1

    plans: list[ClipPlan] = []
    for idx in range(total_parts):
        start = round(idx * float(clip_duration), 3)
        end = (
            round(total_duration, 3)
            if idx == total_parts - 1
            else round(min(total_duration, (idx + 1) * float(clip_duration)), 3)
        )
        part_num = idx + 1
        plans.append(
            ClipPlan(
                part_index=part_num,
                total_parts=total_parts,
                start=start,
                end=end,
                part_label=format_part_label(part_num, total_parts, label_format),
                title=base_title,
                hashtags=tags,
            )
        )
    return plans


def plan_highlight_splits(
    segments: list[tuple[float, float, str, list[str]]],
    total_duration: float,
    clip_duration: int,
    label_format: PartLabelFormat,
) -> list[ClipPlan]:
    """Validate and label AI-selected highlight segments with uniform target duration."""
    valid: list[tuple[float, float, str, list[str]]] = []
    for start, _end, title, tags in segments:
        clamped_start = max(0.0, min(float(start), total_duration))
        clamped_end = min(total_duration, clamped_start + float(clip_duration))
        if clamped_end - clamped_start >= 5.0:
            valid.append((round(clamped_start, 3), round(clamped_end, 3), title, list(tags)))

    if not valid:
        return plan_equal_splits(total_duration, clip_duration, label_format, "Clip Highlight")

    total_parts = len(valid)
    return [
        ClipPlan(
            part_index=idx + 1,
            total_parts=total_parts,
            start=start,
            end=end,
            part_label=format_part_label(idx + 1, total_parts, label_format),
            title=title,
            hashtags=tags,
        )
        for idx, (start, end, title, tags) in enumerate(valid)
    ]
