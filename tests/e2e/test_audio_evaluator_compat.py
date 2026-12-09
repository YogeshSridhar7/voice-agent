from pathlib import Path

import av


FIXTURE = Path(__file__).resolve().parents[1] / "fixtures" / "audio" / "capital_of_france.wav"


def test_evaluator_can_open_audio_fixture_with_faster_whisper_options():
    with av.open(str(FIXTURE), mode="r", metadata_errors="ignore") as container:
        assert any(stream.type == "audio" for stream in container.streams)
