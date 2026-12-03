from pathlib import Path
from types import SimpleNamespace

from clipforge.renderer import build_vertical_filter_complex, escape_ffmpeg_filter_path, render_clip_pair


def test_escape_ffmpeg_filter_path_handles_windows_drive_and_spaces():
    p = Path(r"D:\Projects\clipping forge 2.0\outputs\vid\sub.ass")
    escaped = escape_ffmpeg_filter_path(p)
    assert "\\:" in escaped
    assert "\\" not in escaped.replace("\\:", "").replace("\\'", "")


def test_build_vertical_filter_complex_blur_background_no_black_bars():
    fc = build_vertical_filter_complex()
    assert "boxblur" in fc
    assert "1080:1920" in fc
    assert "overlay=(W-w)/2:(H-h)/2" in fc


def test_render_clip_pair_produces_raw_and_captioned_commands(tmp_path: Path):
    src = tmp_path / "source.mp4"
    src.write_bytes(b"video")
    ass = tmp_path / "sub.ass"
    ass.write_text("[Script Info]\n", encoding="utf-8")
    raw_out = tmp_path / "part1_raw.mp4"
    cap_out = tmp_path / "part1_captioned.mp4"

    calls: list[list[str]] = []

    def fake_runner(cmd, **kwargs):
        calls.append(cmd)
        Path(cmd[-1]).write_bytes(b"rendered")
        return SimpleNamespace(returncode=0, stderr=b"", stdout=b"")

    raw_path, cap_path = render_clip_pair(
        source_video=src,
        raw_output=raw_out,
        captioned_output=cap_out,
        start_sec=10.0,
        end_sec=70.0,
        ass_path=ass,
        runner=fake_runner,
    )

    assert raw_path == raw_out and raw_out.exists()
    assert cap_path == cap_out and cap_out.exists()
    assert len(calls) == 2
    assert "-filter_complex" in calls[0]
    assert any("ass=" in arg for arg in calls[1])
