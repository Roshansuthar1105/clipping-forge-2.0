import shutil
import subprocess
from pathlib import Path
import pytest

from clipforge.models import SubtitleStyle, WordTimestamp
from clipforge.renderer import RenderTask, render_clip_pair, render_clips_parallel
from clipforge.subtitle import generate_ass, group_words_into_blocks


@pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="ffmpeg not installed")
def test_real_ffmpeg_renders_vertical_raw_and_captioned_with_silence_gap(tmp_path: Path):
    src = tmp_path / "input_16x9.mp4"
    # Generate a 10-second 1280x720 synthetic clip with silent audio track
    subprocess.run(
        [
            "ffmpeg",
            "-y",
            "-f",
            "lavfi",
            "-i",
            "testsrc=duration=10:size=1280x720:rate=24",
            "-f",
            "lavfi",
            "-i",
            "anullsrc=channel_layout=stereo:sample_rate=44100",
            "-t",
            "10",
            "-c:v",
            "libx264",
            "-preset",
            "ultrafast",
            "-c:a",
            "aac",
            str(src),
        ],
        check=True,
        capture_output=True,
    )

    words = [
        WordTimestamp(word="Namaste", start=1.0, end=2.0),
        WordTimestamp(word="dosto", start=2.1, end=4.0),
        # Silence 4s..8s
        WordTimestamp(word="Swagat", start=8.0, end=9.5),
    ]
    blocks = group_words_into_blocks(words, silence_gap_sec=0.4)
    ass_text = generate_ass(
        blocks,
        style=SubtitleStyle.YELLOW_BOLD,
        title_overlay="Test Clip",
        part_label="Part 1/1",
        clip_duration=10.0,
    )
    ass_path = tmp_path / "sub.ass"
    ass_path.write_text(ass_text, encoding="utf-8")

    raw_out = tmp_path / "clip_raw.mp4"
    cap_out = tmp_path / "clip_captioned.mp4"

    render_clip_pair(
        source_video=src,
        raw_output=raw_out,
        captioned_output=cap_out,
        start_sec=0.0,
        end_sec=10.0,
        ass_path=ass_path,
    )

    assert raw_out.exists() and raw_out.stat().st_size > 1000
    assert cap_out.exists() and cap_out.stat().st_size > 1000

    probe = subprocess.run(
        [
            "ffprobe",
            "-v",
            "error",
            "-select_streams",
            "v:0",
            "-show_entries",
            "stream=width,height",
            "-of",
            "csv=p=0",
            str(cap_out),
        ],
        check=True,
        capture_output=True,
        text=True,
    )
    assert probe.stdout.strip() == "1080,1920"


@pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="ffmpeg not installed")
def test_real_ffmpeg_parallel_process_pool_renders_two_clips(tmp_path: Path):
    src = tmp_path / "src_4s.mp4"
    subprocess.run(
        [
            "ffmpeg", "-y", "-f", "lavfi", "-i", "testsrc=duration=4:size=640x360:rate=24",
            "-c:v", "libx264", "-preset", "ultrafast", str(src),
        ],
        check=True,
        capture_output=True,
    )
    ass = tmp_path / "p.ass"
    ass.write_text(generate_ass(group_words_into_blocks([WordTimestamp("Hi", 0.2, 1.0)])), encoding="utf-8")

    tasks = [
        RenderTask(src, tmp_path / "p1_raw.mp4", tmp_path / "p1_cap.mp4", 0.0, 2.0, ass),
        RenderTask(src, tmp_path / "p2_raw.mp4", tmp_path / "p2_cap.mp4", 2.0, 4.0, ass),
    ]
    results = render_clips_parallel(tasks, max_workers=2)
    assert len(results) == 2
    for raw_p, cap_p in results:
        assert raw_p.exists() and cap_p.exists()
