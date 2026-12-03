from types import SimpleNamespace

from clipforge.copywriter import generate_copy_and_highlights
from clipforge.models import ClipMode, PartLabelFormat, WordTimestamp
from clipforge.splitter import format_part_label, plan_equal_splits, plan_highlight_splits


def test_format_part_label_variants():
    assert format_part_label(1, 5, PartLabelFormat.PART_OF_TOTAL) == "Part 1/5"
    assert format_part_label(2, 5, PartLabelFormat.PART_SIMPLE) == "Part 2"
    assert format_part_label(3, 5, PartLabelFormat.PART_DASH) == "PART - 3"


def test_plan_equal_splits_creates_uniform_parts():
    plans = plan_equal_splits(
        total_duration=150.0,
        clip_duration=60,
        label_format=PartLabelFormat.PART_OF_TOTAL,
        base_title="Tech Talk",
        hashtags=["#tech", "#shorts"],
    )
    assert len(plans) == 3
    assert (plans[0].start, plans[0].end, plans[0].part_label) == (0.0, 60.0, "Part 1/3")
    assert (plans[1].start, plans[1].end, plans[1].part_label) == (60.0, 120.0, "Part 2/3")
    assert (plans[2].start, plans[2].end, plans[2].part_label) == (120.0, 150.0, "Part 3/3")


def test_plan_highlight_splits_clamps_and_labels():
    plans = plan_highlight_splits(
        segments=[(12.0, 30.0, "Best Hook", ["#viral"]), (100.0, 190.0, "Ending", ["#hindi"])],
        total_duration=150.0,
        clip_duration=60,
        label_format=PartLabelFormat.PART_DASH,
    )
    assert len(plans) == 2
    assert plans[0].part_label == "PART - 1"
    # Enforces uniform clip_duration (60s) from start when video has room
    assert plans[0].start == 12.0 and plans[0].end == 72.0
    assert plans[1].end == 150.0
    assert plans[1].part_label == "PART - 2"


def test_copywriter_parses_groq_json_response():
    words = [WordTimestamp(word="Dosto", start=0.5, end=1.0)]
    payload = (
        '{"title": "AI Kya Karega?", "hashtags": ["#ai", "#hindishorts"], '
        '"highlights": [{"start": 0.0, "end": 60.0, "title": "AI Hook", "hashtags": ["#viral"]}]}'
    )

    class FakeCompletions:
        def create(self, **kwargs):
            return SimpleNamespace(
                choices=[SimpleNamespace(message=SimpleNamespace(content=payload))]
            )

    fake_client = SimpleNamespace(chat=SimpleNamespace(completions=FakeCompletions()))
    title, tags, highlights = generate_copy_and_highlights(
        words=words,
        video_title="Original",
        clip_mode=ClipMode.AUTO_HIGHLIGHT,
        clip_duration=60,
        total_duration=120.0,
        api_key="test-key",
        client=fake_client,
    )

    assert title == "AI Kya Karega?"
    assert tags == ["#ai", "#hindishorts"]
    assert len(highlights) == 1
    assert highlights[0][2] == "AI Hook"
