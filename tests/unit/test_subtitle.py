from clipforge.models import SubtitleStyle, WordTimestamp
from clipforge.subtitle import (
    generate_ass,
    group_words_into_blocks,
    slice_words_for_clip,
)


def _parse_ass_time(t: str) -> float:
    h, m, s = t.split(":")
    return int(h) * 3600 + int(m) * 60 + float(s)


def test_silent_gap_over_0_4s_suppresses_subtitles():
    # Sentence spans 1s-10s with silence between 4.0s and 8.0s
    words = [
        WordTimestamp(word="Namaste", start=1.0, end=1.8),
        WordTimestamp(word="dosto", start=1.9, end=2.6),
        WordTimestamp(word="aaj", start=2.7, end=3.2),
        WordTimestamp(word="dekho", start=3.3, end=4.0),
        # 4.0s silence gap (4.0 -> 8.0)
        WordTimestamp(word="kya", start=8.0, end=8.6),
        WordTimestamp(word="hua", start=8.7, end=9.3),
        WordTimestamp(word="yahan", start=9.4, end=10.0),
    ]

    blocks = group_words_into_blocks(words, max_words=5, max_chars=84, silence_gap_sec=0.4)

    assert len(blocks) == 2
    assert blocks[0].start == 1.0
    assert blocks[0].end == 4.0
    assert blocks[0].text == "Namaste dosto aaj dekho"

    assert blocks[1].start == 8.0
    assert blocks[1].end == 10.0
    assert blocks[1].text == "kya hua yahan"

    # Verify NO block overlaps the silent region (4.0, 8.0)
    for b in blocks:
        assert not (b.start < 8.0 and b.end > 4.0)


def test_respects_max_words_and_84_char_limit():
    words = [
        WordTimestamp(word="supercalifragilisticexpialidocious", start=0.0, end=1.0),
        WordTimestamp(word="supercalifragilisticexpialidocious", start=1.1, end=2.0),
        WordTimestamp(word="extraordinarywordheretobreak84chars", start=2.1, end=3.0),
    ]
    blocks = group_words_into_blocks(words, max_words=5, max_chars=84, silence_gap_sec=0.4)
    assert all(len(b.text) <= 84 for b in blocks)
    assert len(blocks) >= 2

    many_words = [
        WordTimestamp(word=f"w{i}", start=i * 0.2, end=i * 0.2 + 0.15)
        for i in range(12)
    ]
    blocks_5 = group_words_into_blocks(many_words, max_words=5, max_chars=84, silence_gap_sec=0.4)
    assert all(1 <= len(b.words) <= 5 for b in blocks_5)


def test_slice_words_for_clip_shifts_timestamps():
    words = [
        WordTimestamp(word="before", start=5.0, end=6.0),
        WordTimestamp(word="inside1", start=60.5, end=61.0),
        WordTimestamp(word="inside2", start=62.0, end=63.0),
        WordTimestamp(word="after", start=125.0, end=126.0),
    ]
    sliced = slice_words_for_clip(words, clip_start=60.0, clip_end=120.0)
    assert [w.word for w in sliced] == ["inside1", "inside2"]
    assert sliced[0].start == 0.5
    assert sliced[0].end == 1.0
    assert sliced[1].start == 2.0
    assert sliced[1].end == 3.0


def test_generate_ass_uses_nirmala_ui_and_preserves_silence_gap():
    words = [
        WordTimestamp(word="Pehla", start=1.0, end=2.0),
        WordTimestamp(word="baad", start=8.0, end=9.0),
    ]
    blocks = group_words_into_blocks(words, silence_gap_sec=0.4)
    ass = generate_ass(
        blocks,
        style=SubtitleStyle.YELLOW_BOLD,
        title_overlay="My Viral Title",
        part_label="Part 1/3",
        clip_duration=10.0,
    )

    assert "PlayResX: 1080" in ass
    assert "PlayResY: 1920" in ass
    assert "Nirmala UI" in ass
    assert "My Viral Title" in ass
    assert "Part 1/3" in ass

    dialogue_lines = [
        line for line in ass.splitlines()
        if line.startswith("Dialogue:") and ",Subtitle," in line
    ]
    assert len(dialogue_lines) == 2
    for line in dialogue_lines:
        parts = line.split(",", 9)
        start_s = _parse_ass_time(parts[1])
        end_s = _parse_ass_time(parts[2])
        # Neither subtitle dialogue spans into 2.0..8.0 silence
        assert not (start_s < 8.0 and end_s > 2.0)


def test_generate_ass_supports_all_three_presets():
    blocks = group_words_into_blocks([WordTimestamp(word="Hello", start=0.5, end=1.5)])
    outputs = {
        style: generate_ass(blocks, style=style)
        for style in (
            SubtitleStyle.YELLOW_BOLD,
            SubtitleStyle.CYAN_MODERN,
            SubtitleStyle.WHITE_MINIMAL,
        )
    }
    assert len(set(outputs.values())) == 3
    for content in outputs.values():
        assert "Nirmala UI" in content


def test_negative_timestamps_clamp_cleanly_with_end_ge_start():
    words = [WordTimestamp(word="Test", start=-0.5, end=-0.1)]
    blocks = group_words_into_blocks(words)
    assert len(blocks) == 1
    assert blocks[0].start == 0.0
    assert blocks[0].end >= blocks[0].start
