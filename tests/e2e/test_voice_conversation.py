"""Black-box recorded-audio tests of Pipecat Playground, via SmallWebRTC."""
import base64
import json
import os
import re
from datetime import datetime, timezone
from hashlib import sha256
from pathlib import Path
from uuid import uuid4

from playwright.sync_api import expect

ROOT = Path(__file__).resolve().parents[1]
URL = os.getenv("VOICE_AGENT_URL", "http://localhost:7860/client/")
MODEL_LABEL = os.getenv("TEST_MODEL_LABEL", "qwen3:8b")  # label, not server config
SCENARIO = ROOT / "scenarios" / "capital_of_france.json"
PROBE = ROOT / "helpers" / "media_probe.js"
LIMIT_MS = int(os.getenv("VOICE_TEST_TIMEOUT_MS", "120000"))


def test_speech_to_speech(playwright):
    """E2E-001: replay recorded caller turns through the real voice pipeline."""
    scenario = json.loads(SCENARIO.read_text(encoding="utf-8"))
    assert scenario["turns"], f"Scenario has no turns: {SCENARIO}"
    turn_specs = scenario["turns"]
    fixtures = []
    for spec in turn_specs:
        fixture = (SCENARIO.parent / spec["audio"]).resolve()
        assert fixture.is_file(), (
            f"Missing {fixture}; run python scripts/make_fixture.py"
        )
        fixtures.append((fixture, fixture.read_bytes()))

    run_dir = ROOT / "reports" / (
        datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ") + "-" + uuid4().hex[:8]
    )
    run_dir.mkdir(parents=True)
    report = {
        "case_id": scenario["scenario_id"],
        "description": scenario["description"],
        "url": URL,
        "model_label": MODEL_LABEL,
        "result": "failed",
        "stage": "browser launch",
        "turns": [
            {
                "index": index,
                "user_audio_file": str(fixture.relative_to(ROOT)),
                "fixture_sha256": sha256(payload).hexdigest(),
                "reference_transcript": spec["reference_transcript"],
                "expected_outcome": spec["expected_outcome"],
                "required_facts": spec["required_facts"],
            }
            for index, (spec, (fixture, payload)) in enumerate(
                zip(turn_specs, fixtures, strict=True)
            )
        ],
    }
    console = []
    browser = None
    page = None
    context = None

    def save_audio(index, data):
        if not data:
            return
        path = run_dir / f"response-{index}.webm"
        path.write_bytes(base64.b64decode(data["base64"], validate=True))
        turn_report = report["turns"][index]
        turn_report["response_audio_file"] = path.name
        turn_report["response_audio_bytes"] = data["bytes"]
        turn_report["response_audio_mime_type"] = data["mimeType"]
        turn_report["timing"] = data["timing"]

    try:
        browser = playwright.chromium.launch(
            headless=os.getenv("VOICE_TEST_HEADED", "1") != "1",
            args=["--use-fake-device-for-media-stream"],
        )
        context = browser.new_context(permissions=["microphone", "camera"])
        page = context.new_page()
        page.on("console", lambda msg: console.append(f"{msg.type}: {msg.text}"))
        page.on("pageerror", lambda exc: console.append(f"pageerror: {exc}"))
        page.add_init_script(path=PROBE)
        report["stage"] = "open Playground"
        page.goto(URL, wait_until="domcontentloaded", timeout=30_000)
        expect(page.get_by_text("Pipecat Playground", exact=True)).to_be_visible()
        connect = page.get_by_role("button", name="Connect", exact=True)
        expect(connect).to_be_enabled(timeout=30_000)

        report["stage"] = "connect and greet"
        page.evaluate("() => window.__voiceE2E.markCallStart()")
        connect.click()
        page.wait_for_function(
            "() => window.__voiceE2E?.snapshot().greetingFinished === true",
            timeout=LIMIT_MS,
        )
        report["connection"] = page.evaluate("() => window.__voiceE2E.snapshot()")
        assert any(p["connectionState"] == "connected"
                   for p in report["connection"]["peers"]), report["connection"]
        for index, (turn_spec, (_, payload)) in enumerate(
            zip(turn_specs, fixtures, strict=True)
        ):
            report["stage"] = f"inject caller audio turn {index + 1}"
            page.evaluate(
                "(wav) => window.__voiceE2E.startQuestion(wav)",
                base64.b64encode(payload).decode("ascii"),
            )
            report["stage"] = f"receive agent response turn {index + 1}"
            page.wait_for_function(
                "index => window.__voiceE2E?.snapshot().turns[index]?.responseFinished === true",
                arg=index,
                timeout=LIMIT_MS,
            )
            page.wait_for_function(
                "index => (window.__voiceE2E?.snapshot().turns[index]?.userTranscriptions.length || 0) > 0",
                arg=index,
                timeout=min(LIMIT_MS, 30_000),
            )
            state = page.evaluate(
                "(index) => window.__voiceE2E.snapshot().turns[index]",
                index,
            )
            assert state["userTranscriptions"], (
                f"Pipecat did not report a final user transcript for turn {index + 1}"
            )
            report["turns"][index]["agent_transcript"] = state["userTranscriptions"][-1]
            audio_data = page.evaluate("() => window.__voiceE2E.stopRecording()")
            save_audio(index, audio_data)
            assert report["turns"][index].get("response_audio_bytes", 0) > 0, (
                f"Received empty audio recording for turn {index + 1}"
            )
            assert report["turns"][index]["timing"]["responseLatencyMs"] is not None, (
                f"Could not measure response latency for turn {index + 1}"
            )
            report["turns"][index]["expected_outcome"] = turn_spec["expected_outcome"]

        report["stage"] = "disconnect"
        # The disconnected screenshot only proves the Connect selector; if the
        # connected control differs, closing the page still tears down WebRTC.
        disconnect = page.get_by_role("button", name="Disconnect", exact=True)
        if disconnect.count() == 1 and disconnect.is_visible():
            disconnect.click()
            expect(connect).to_be_visible(timeout=15_000)
            report["disconnect"] = "clicked Disconnect; Connect returned"
        else:
            report["disconnect"] = "closed browser session (Disconnect locator not available)"
        page.screenshot(path=run_dir / "final.png")
        context.close()
        context = None
        page = None
        browser.close()
        browser = None

        # Transcribe only after closing the browser session, keeping evaluation
        # inference outside the measured response time.
        report["stage"] = "independent speech validation"
        from faster_whisper import WhisperModel

        model = WhisperModel(
            os.getenv("EVAL_TRANSCRIBER_MODEL", "tiny.en"),
            device="cpu",
            compute_type="auto",
        )
        for turn_report in report["turns"]:
            response_path = run_dir / turn_report["response_audio_file"]
            segments, _ = model.transcribe(
                str(response_path),
                language="en",
                beam_size=1,
                vad_filter=True,
            )
            transcript = " ".join(segment.text.strip() for segment in segments).strip()
            turn_report["response_transcript"] = transcript
            transcript_path = run_dir / f"transcript-{turn_report['index']}.txt"
            transcript_path.write_text(transcript + "\n", encoding="utf-8")
            turn_report["response_transcript_file"] = transcript_path.name
            missing_facts = [
                fact
                for fact in turn_report["required_facts"]
                if not re.search(rf"\b{re.escape(fact)}\b", transcript, re.IGNORECASE)
            ]
            assert not missing_facts, (
                f"Required facts {missing_facts!r} missing from captured speech "
                f"for turn {turn_report['index'] + 1}; got {transcript!r}. "
                f"Review {response_path} to distinguish evaluator error."
            )
        report["result"] = "passed"
        report["stage"] = "complete"
        for turn_report in report["turns"]:
            print(
                f"\nTurn {turn_report['index'] + 1} response: "
                f"{turn_report['response_transcript']}"
            )
            print(
                "Pipecat Whisper transcript: "
                f"{turn_report['agent_transcript']}"
            )
            print(
                "Response latency: "
                f"{turn_report['timing']['responseLatencyMs']} ms"
            )
    except BaseException as error:
        report["error"] = f"{type(error).__name__}: {error}"
        if page is not None and not page.is_closed():
            try:
                report["diagnostics"] = page.evaluate(
                    "() => window.__voiceE2E?.snapshot()"
                )
                page.screenshot(path=run_dir / "failure.png", timeout=5_000)
            except Exception as diag_error:
                report["diagnostics_error"] = str(diag_error)
            for index, turn_report in enumerate(report["turns"]):
                if turn_report.get("response_audio_file"):
                    continue
                try:
                    save_audio(
                        index,
                        page.evaluate(
                            "() => window.__voiceE2E?.stopRecording()"
                        ),
                    )
                except Exception as audio_error:
                    report.setdefault("audio_capture_errors", []).append(str(audio_error))
        raise
    finally:
        for resource in (context, browser):
            if resource is not None:
                try:
                    resource.close()
                except Exception as cleanup_error:
                    report.setdefault("cleanup_errors", []).append(str(cleanup_error))
        (run_dir / "browser.log").write_text("\n".join(console), encoding="utf-8")
        (run_dir / "result.json").write_text(
            json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
        )
        print(f"\nTest evidence: {run_dir}")
