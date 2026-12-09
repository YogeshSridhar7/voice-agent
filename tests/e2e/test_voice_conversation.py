"""Black-box speech-to-speech test of Pipecat Playground, via SmallWebRTC."""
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
FIXTURE = ROOT / "fixtures" / "audio" / "capital_of_france.wav"
PROBE = ROOT / "helpers" / "media_probe.js"
LIMIT_MS = int(os.getenv("VOICE_TEST_TIMEOUT_MS", "120000"))


def test_speech_to_speech(playwright):
    """E2E-001: real browser connection, real speech, actual spoken answer."""
    assert FIXTURE.exists(), f"Missing {FIXTURE}; run python scripts/make_fixture.py"
    run_dir = ROOT / "reports" / (
        datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ") + "-" + uuid4().hex[:8]
    )
    run_dir.mkdir(parents=True)
    payload = FIXTURE.read_bytes()
    report = {
        "case_id": "E2E-001",
        "url": URL,
        "model_label": MODEL_LABEL,
        "fixture_sha256": sha256(payload).hexdigest(),
        "expected_answer": "Paris",
        "result": "failed",
        "stage": "browser launch",
    }
    console = []
    browser = None
    page = None
    context = None
    recording_saved = False

    def save_audio():
        nonlocal recording_saved
        if recording_saved or page is None:
            return
        data = page.evaluate("() => window.__voiceE2E?.stopRecording()")
        if data:
            path = run_dir / "response.webm"
            path.write_bytes(base64.b64decode(data["base64"], validate=True))
            report["audio_file"] = path.name
            report["response_audio_bytes"] = data["bytes"]
            report["response_audio_mime_type"] = data["mimeType"]
            report["timing"] = data["timing"]
            recording_saved = True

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
        connect.click()
        page.wait_for_function(
            "() => window.__voiceE2E?.snapshot().greetingFinished === true",
            timeout=LIMIT_MS,
        )
        report["connection"] = page.evaluate("() => window.__voiceE2E.snapshot()")
        assert any(p["connectionState"] == "connected"
                   for p in report["connection"]["peers"]), report["connection"]
        report["stage"] = "inject audio question"
        page.evaluate("(wav) => window.__voiceE2E.startQuestion(wav)",
                      base64.b64encode(payload).decode("ascii"))
        report["stage"] = "receive response audio"
        page.wait_for_function(
            "() => window.__voiceE2E?.snapshot().responseFinished === true",
            timeout=LIMIT_MS,
        )
        save_audio()
        assert report["response_audio_bytes"] > 0, "Received empty audio recording"
        assert report["timing"]["firstRemoteAudioAfterFixtureEndMs"] is not None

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
        segments, _ = model.transcribe(str(run_dir / "response.webm"),
                                      language="en", beam_size=1, vad_filter=True)
        transcript = " ".join(seg.text.strip() for seg in segments).strip()
        report["response_transcript"] = transcript
        (run_dir / "transcript.txt").write_text(transcript + "\n", encoding="utf-8")
        assert re.search(r"\bParis\b", transcript, re.IGNORECASE), (
            f"Expected Paris in captured speech; got {transcript!r}. "
            f"Review {run_dir / 'response.webm'} to distinguish evaluator error."
        )
        report["result"] = "passed"
        report["stage"] = "complete"
        print(f"\nCaptured response: {transcript}")
        print(f"Browser audio onset relative to fixture end: "
              f"{report['timing']['firstRemoteAudioAfterFixtureEndMs']} ms")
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
            try:
                save_audio()
            except Exception as audio_error:
                report["audio_capture_error"] = str(audio_error)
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
