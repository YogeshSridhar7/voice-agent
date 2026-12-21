"""Score one captured Pipecat voice run with local DeepEval metrics."""

import argparse
import json
import wave
from pathlib import Path
from typing import Any

import av
from deepeval.metrics import (
    AudioIntegrityMetric,
    GEval,
    SpeechIntelligibilityMetric,
    TranscriptionAccuracyMetric,
    TurnTakingNaturalnessMetric,
)
from deepeval.models import OllamaModel
from deepeval.test_case import (
    Audio,
    ConversationalTestCase,
    LLMTestCase,
    SingleTurnParams,
    Turn,
)

TEST_ROOT = Path(__file__).resolve().parents[1]
JUDGE_MODEL = "qwen3:8b"
JUDGE_BASE_URL = "http://localhost:11434"
OUTPUT_SAMPLE_RATE = 24_000
TRAILING_AUDIO_MS = 250


def _read_wav_duration(path: Path) -> tuple[float, int]:
    with wave.open(str(path), "rb") as wav:
        return wav.getnframes() / wav.getframerate(), wav.getframerate()


def _write_response_wav(
    source_path: Path,
    output_path: Path,
    *,
    recording_start_ms: int,
    response_start_ms: int,
    response_end_ms: int,
) -> float:
    """Convert captured WebM/Opus to trimmed mono PCM WAV and return its duration."""
    if response_start_ms <= recording_start_ms or response_end_ms <= response_start_ms:
        raise ValueError(f"Invalid response audio timing for {source_path}")

    decoded_frames: list[bytes] = []
    with av.open(str(source_path), mode="r", metadata_errors="ignore") as container:
        stream = next((item for item in container.streams if item.type == "audio"), None)
        if stream is None:
            raise ValueError(f"No audio stream found in {source_path}")

        resampler = av.AudioResampler(
            format="s16",
            layout="mono",
            rate=OUTPUT_SAMPLE_RATE,
        )
        for decoded_frame in container.decode(stream):
            decoded_frames.extend(
                frame.to_ndarray().tobytes()
                for frame in resampler.resample(decoded_frame)
            )
        decoded_frames.extend(
            frame.to_ndarray().tobytes()
            for frame in resampler.resample(None)
        )

    pcm = b"".join(decoded_frames)
    if not pcm:
        raise ValueError(f"Decoded no audio samples from {source_path}")

    bytes_per_sample = 2
    clip_start_seconds = (response_start_ms - recording_start_ms) / 1000
    clip_end_seconds = (
        response_end_ms - recording_start_ms + TRAILING_AUDIO_MS
    ) / 1000
    start_byte = max(0, round(clip_start_seconds * OUTPUT_SAMPLE_RATE) * bytes_per_sample)
    end_byte = min(
        len(pcm),
        round(clip_end_seconds * OUTPUT_SAMPLE_RATE) * bytes_per_sample,
    )
    trimmed_pcm = pcm[start_byte:end_byte]
    if not trimmed_pcm:
        raise ValueError(f"Response timing selected no samples from {source_path}")

    output_path.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(output_path), "wb") as wav:
        wav.setnchannels(1)
        wav.setsampwidth(bytes_per_sample)
        wav.setframerate(OUTPUT_SAMPLE_RATE)
        wav.writeframes(trimmed_pcm)

    return len(trimmed_pcm) / bytes_per_sample / OUTPUT_SAMPLE_RATE


def _build_conversation_case(
    report: dict[str, Any],
    run_dir: Path,
) -> ConversationalTestCase:
    turns: list[Turn] = []
    for turn_report in report["turns"]:
        fixture_path = (TEST_ROOT / turn_report["user_audio_file"]).resolve()
        response_source = run_dir / turn_report["response_audio_file"]
        response_wav = run_dir / f"response-{turn_report['index']}.wav"
        timing = turn_report["timing"]

        if not fixture_path.is_file():
            raise FileNotFoundError(f"Missing caller fixture: {fixture_path}")
        if not response_source.is_file():
            raise FileNotFoundError(f"Missing captured response: {response_source}")

        fixture_duration, fixture_sample_rate = _read_wav_duration(fixture_path)
        response_duration = _write_response_wav(
            response_source,
            response_wav,
            recording_start_ms=timing["recordingStartMs"],
            response_start_ms=timing["responseStartMs"],
            response_end_ms=timing["responseEndMs"],
        )

        turns.extend(
            [
                Turn(
                    role="user",
                    content=turn_report["reference_transcript"],
                    audio=Audio(
                        url=str(fixture_path),
                        duration=fixture_duration,
                        sampleRate=fixture_sample_rate,
                        encoding="wav",
                        start_time=timing["questionStartMs"] / 1000,
                    ),
                ),
                Turn(
                    role="assistant",
                    content=turn_report["response_transcript"],
                    provider_transcript=turn_report["agent_transcript"],
                    audio=Audio(
                        url=str(response_wav),
                        duration=response_duration,
                        sampleRate=OUTPUT_SAMPLE_RATE,
                        encoding="wav",
                        start_time=timing["responseStartMs"] / 1000,
                    ),
                    latency_ms=timing["responseLatencyMs"],
                ),
            ]
        )

    return ConversationalTestCase(
        scenario=report["description"],
        expected_outcome="; ".join(
            turn["expected_outcome"] for turn in report["turns"]
        ),
        turns=turns,
    )


def _measure(metric: Any, test_case: Any) -> dict[str, Any]:
    metric.measure(test_case)
    result = {
        "score": metric.score,
        "reason": metric.reason,
    }
    if hasattr(metric, "score_breakdown"):
        result["score_breakdown"] = metric.score_breakdown
    return result


def evaluate_run(result_path: Path) -> Path:
    report = json.loads(result_path.read_text(encoding="utf-8"))
    if report["result"] != "passed":
        raise ValueError(f"Voice run did not pass its smoke assertions: {result_path}")

    run_dir = result_path.parent
    conversation_case = _build_conversation_case(report, run_dir)
    judge = OllamaModel(
        model=JUDGE_MODEL,
        base_url=JUDGE_BASE_URL,
        temperature=0,
    )

    answer_results = []
    for turn_report in report["turns"]:
        answer_case = LLMTestCase(
            input=turn_report["reference_transcript"],
            actual_output=turn_report["response_transcript"],
            expected_output=turn_report["expected_outcome"],
        )
        answer_metric = GEval(
            name="Answer correctness",
            criteria=(
                "Determine whether the spoken answer accurately resolves the "
                "caller's question and includes the required facts. Accept "
                "semantically equivalent wording; do not require an exact "
                "sentence match."
            ),
            evaluation_params=[
                SingleTurnParams.INPUT,
                SingleTurnParams.ACTUAL_OUTPUT,
                SingleTurnParams.EXPECTED_OUTPUT,
            ],
            model=judge,
        )
        answer_results.append(_measure(answer_metric, answer_case))

    metrics = {
        "transcription_accuracy": TranscriptionAccuracyMetric(
            use_llm=False,
            compare_against="content",
        ),
        "audio_integrity": AudioIntegrityMetric(eval_mode="deterministic"),
        "speech_intelligibility": SpeechIntelligibilityMetric(
            eval_mode="deterministic",
        ),
        "turn_taking": TurnTakingNaturalnessMetric(eval_mode="deterministic"),
    }
    results = {
        name: _measure(metric, conversation_case)
        for name, metric in metrics.items()
    }
    results["answer_correctness"] = answer_results

    output = {
        "case_id": report["case_id"],
        "agent_model_label": report["model_label"],
        "judge": {
            "provider": "ollama",
            "model": JUDGE_MODEL,
            "base_url": JUDGE_BASE_URL,
        },
        "threshold_policy": "report_only",
        "metrics": results,
    }
    output_path = run_dir / "deepeval.json"
    output_path.write_text(
        json.dumps(output, indent=2, ensure_ascii=False, default=str) + "\n",
        encoding="utf-8",
    )
    return output_path


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "result",
        type=Path,
        help="Path to a passed Playwright run's result.json",
    )
    args = parser.parse_args()
    result_path = args.result.resolve()
    if not result_path.is_file():
        parser.error(f"Result file does not exist: {result_path}")

    output_path = evaluate_run(result_path)
    print(f"DeepEval report: {output_path}")


if __name__ == "__main__":
    main()
