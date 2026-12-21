import math
import wave
from array import array
from pathlib import Path

import pytest
from scripts.evaluate_voice_run import _write_response_wav


def _write_test_audio(path: Path) -> None:
    sample_rate = 48_000
    samples = array("h")
    for index in range(sample_rate * 2):
        if sample_rate // 2 <= index < sample_rate * 3 // 2:
            samples.append(int(8000 * math.sin(2 * math.pi * 440 * index / sample_rate)))
        else:
            samples.append(0)

    with wave.open(str(path), "wb") as wav:
        wav.setnchannels(1)
        wav.setsampwidth(2)
        wav.setframerate(sample_rate)
        wav.writeframes(samples.tobytes())


def test_response_audio_conversion_resamples_and_trims_by_browser_timing(tmp_path):
    source = tmp_path / "captured-response.wav"
    output = tmp_path / "response.wav"
    _write_test_audio(source)

    duration = _write_response_wav(
        source,
        output,
        recording_start_ms=0,
        response_start_ms=500,
        response_end_ms=1500,
    )

    with wave.open(str(output), "rb") as wav:
        assert wav.getframerate() == 24_000
        assert wav.getnchannels() == 1
        assert wav.getsampwidth() == 2
        assert wav.getnframes() == 30_000
    assert duration == pytest.approx(1.25)


def test_response_audio_conversion_rejects_invalid_timing(tmp_path):
    source = tmp_path / "captured-response.wav"
    _write_test_audio(source)

    with pytest.raises(ValueError, match="Invalid response audio timing"):
        _write_response_wav(
            source,
            tmp_path / "response.wav",
            recording_start_ms=1000,
            response_start_ms=500,
            response_end_ms=1500,
        )
