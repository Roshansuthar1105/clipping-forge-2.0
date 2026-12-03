from pathlib import Path
from types import SimpleNamespace
import pytest

from clipforge.transcriber import (
    RateLimitExceeded,
    parse_whisper_words,
    transcribe_audio_with_groq,
)


class FakeRateLimitError(Exception):
    status_code = 429


def test_parse_whisper_words_handles_objects_and_dicts():
    resp = SimpleNamespace(
        words=[
            SimpleNamespace(word=" Namaste ", start=0.2, end=0.8),
            {"word": "dosto", "start": 0.9, "end": 1.4},
            {"word": "   ", "start": 1.5, "end": 1.6},
        ]
    )
    words = parse_whisper_words(resp)
    assert len(words) == 2
    assert words[0].word == "Namaste"
    assert words[1].word == "dosto"


def test_transcribe_retries_on_429_and_succeeds(tmp_path: Path):
    audio = tmp_path / "audio.mp3"
    audio.write_bytes(b"mp3-bytes")
    sleeps: list[float] = []
    attempts = 0

    class FakeTranscriptions:
        def create(self, **kwargs):
            nonlocal attempts
            attempts += 1
            assert kwargs["timestamp_granularities"] == ["word"]
            if attempts < 3:
                raise FakeRateLimitError("429 Too Many Requests")
            return SimpleNamespace(words=[{"word": "Namaste", "start": 0.5, "end": 1.0}])

    fake_client = SimpleNamespace(audio=SimpleNamespace(transcriptions=FakeTranscriptions()))
    words = transcribe_audio_with_groq(
        audio_path=audio,
        api_key="test-key",
        max_retries=3,
        base_delay=1.0,
        client=fake_client,
        sleep_fn=sleeps.append,
    )

    assert len(words) == 1
    assert words[0].word == "Namaste"
    assert sleeps == [1.0, 2.0]


def test_transcribe_raises_rate_limit_exceeded_for_rq_requeue(tmp_path: Path):
    audio = tmp_path / "audio.mp3"
    audio.write_bytes(b"mp3-bytes")
    sleeps: list[float] = []

    class Always429:
        def create(self, **kwargs):
            raise FakeRateLimitError("429 Too Many Requests")

    fake_client = SimpleNamespace(audio=SimpleNamespace(transcriptions=Always429()))
    with pytest.raises(RateLimitExceeded) as exc:
        transcribe_audio_with_groq(
            audio_path=audio,
            api_key="test-key",
            max_retries=2,
            base_delay=1.0,
            client=fake_client,
            sleep_fn=sleeps.append,
        )

    assert exc.value.retry_after_sec >= 2.0
    assert sleeps == [1.0]
