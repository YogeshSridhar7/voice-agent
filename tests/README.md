# Voice Agent — recorded-audio E2E and DeepEval

This is a separate Python test project targeting **the existing Pipecat Playground** at
`http://localhost:7860/client/`. It does not import or modify `server/bot.py`,
change the production transport, or mock any of the agent's AI services.

## Requirements

- macOS with Python 3.12, uv, and your existing running Pipecat agent.
- Deepgram and Cartesia credentials plus `CARTESIA_VOICE_ID` in `server/.env`
  when using the default Pipecat speech profile (`STT_PROVIDER=deepgram`,
  `TTS_PROVIDER=cartesia`).
- LiveKit Cloud API key and secret in `server/.env` when `LLM_PROVIDER=livekit`
  (the default profile uses Gemma 4 through LiveKit Inference).
- Internet access for the first dependency, Chromium, and evaluation transcriber
  downloads. Hosted inference may be subject to LiveKit project quotas and pricing.
- An independent CPU-based Faster-Whisper evaluator (tiny.en by default); it
  transcribes the returned WebRTC audio **after** the browser test session ends.
- Local Ollama with `qwen3:8b` for DeepEval's fixed answer-quality judge. The
  judge runs on `localhost` and is independent of the Pipecat LLM profile.

## Setup

From the project root:

```bash
cd tests
uv sync
uv run playwright install chromium
uv run python scripts/make_fixture.py
```

The fixture generator uses macOS's built-in `say` and `afconvert` commands.
It creates a mono 16 kHz PCM WAV file saying "What is the capital of France?" and
trims long leading/trailing silence. You can instead record your own speech and
place a PCM WAV file at `fixtures/audio/capital_of_france.wav`. The first test
assumes that exact question. Preserve the same file for model comparisons.

This project intentionally has its own uv lockfile and virtual environment,
separate from the bot's dependencies. Faster-Whisper calls a PyAV API that is
not present in PyAV 19, so the evaluator pins PyAV below 19 without changing
the server's environment.

Check the local judge model before running evaluation:

```bash
ollama list
ollama pull qwen3:8b  # only if it is not already installed
```

DeepEval is installed only in this test project. The evaluator configures
`OllamaModel` directly; it does not change global DeepEval settings or send the
answer-judge request to a hosted provider.

## Run

Terminal 1 (existing server; no source edits):
```bash
cd server
uv run python -m runtimes.pipecat.agent
```

`uv run bot.py` remains available as a compatibility launcher. The following
manual browser command is optional; Playwright opens its own Chromium session:

With the bot running, open the Pipecat client on macOS:

```bash
open http://localhost:7860/client/
```

Terminal 2 (independent tests):
```bash
cd tests
uv run pytest e2e/test_voice_conversation.py -v -s \
  --html=reports/latest.html --self-contained-html
```

  The test opens Chromium, connects through the real SmallWebRTC path, waits for
  the greeting to finish, and replays each WAV in
  [`scenarios/capital_of_france.json`](scenarios/capital_of_france.json) through a
  virtual microphone. It captures Pipecat's final user transcription from RTVI,
  records each spoken reply, disconnects, and independently transcribes the reply
  audio. Required facts must appear in that audio transcript. This deterministic
  assertion is a smoke check, not a proof of general factual accuracy; review the
  recording if it fails.

  After a passed browser run, use the evidence directory printed by pytest to run
  DeepEval:

  ```bash
  uv run python scripts/evaluate_voice_run.py reports/<run-id>/result.json
  ```

  The evaluator writes `deepeval.json` and PCM WAV clips beside the original
  recordings. It reports:

  - answer correctness using DeepEval `GEval` with the local Ollama `qwen3:8b`
    judge;
  - transcription accuracy by comparing each scenario's reference text with
    Pipecat's own configured STT transcript (Deepgram by default), using the
    deterministic word-error check;
  - deterministic audio integrity, speech intelligibility and sequential
    turn-taking metrics.

  Metric scores are report-only in this first baseline; the required-fact smoke
  assertion remains a hard test check. A one-turn case cannot establish
  turn-consistency or exercise barge-in. The evaluator does not use RAG metrics:
  the current server has no retrieval/context-fetching component.

This Playwright test targets the Pipecat Playground only. The optional LiveKit
runtime uses LiveKit rooms and is currently exercised manually through the
LiveKit Agent Console; the Pipecat browser page cannot connect to it.

To start the LiveKit runtime, configure `LIVEKIT_URL`, `LIVEKIT_API_KEY`, and
`LIVEKIT_API_SECRET` in `server/.env`, then run this in another terminal:

```bash
cd server
uv sync --locked --group livekit
uv run --locked --group livekit python -m runtimes.livekit.agent dev
```

Open the Agent Console for the same LiveKit Cloud project and start a session.
Use the same question and fixture conditions as the Pipecat run, then compare
the reported metrics and listen to each captured answer. These are currently
manual, framework-specific checks; this Playwright pack does not automate
LiveKit Console sessions.

Do not speak into your physical microphone: this harness uses a synthetic browser
device and replaces only the microphone track with controlled audio. It does not
replace the server, the WebRTC signalling, STT, LLM or TTS. Test-specific media
instrumentation is injected before the browser page scripts load.

## Configuration

```bash
VOICE_AGENT_URL=http://localhost:7860/client/ \
TEST_MODEL_LABEL=livekit/google-gemma-4-31b-it \
VOICE_TEST_TIMEOUT_MS=120000 \
uv run pytest e2e/test_voice_conversation.py -v -s
```

- `VOICE_AGENT_URL`: browser URL. Default is the screenshot's actual URL.
- `TEST_MODEL_LABEL`: metadata only; it does **not** switch the running model.
- `VOICE_TEST_TIMEOUT_MS`: timeout for greeting and speech separately (120 s
  allows for slow first-run downloads and model startup).
- `VOICE_TEST_HEADED=0`: optionally launch without a visible browser. Start headed.
- `EVAL_TRANSCRIBER_MODEL=tiny.en`: evaluator model; if recognition is inaccurate,
  a larger CPU model can be selected. Keep the evaluator fixed in comparisons.

## Evidence

A unique subdirectory of `reports/` contains:

- `result.json`: pass/fail, failing stage, per-turn fixture hashes and reference
  text, Pipecat transcript, independent reply transcript, timing, connection
  state and model label.
- `response-<turn>.webm`: captured reply audio for each turn.
- `transcript-<turn>.txt`: independent Faster-Whisper transcription of each
  spoken reply.
- `response-<turn>.wav`: trimmed PCM audio prepared for DeepEval.
- `deepeval.json`: report-only score, reason and voice-metric breakdowns.
- `browser.log`: console and page errors.
- `failure.png` or `final.png`: diagnostics or completed browser state.
- `latest.html`: pytest HTML report for the latest invocation (if enabled).

Only report evidence you actually obtained; don't publish genuine private
recordings or logs. Generated reports are ignored by Git. Review and redact
any demonstration artefacts before committing a deliberately selected copy.

## Measurement and future model comparisons

The probe records **browser-received audio onset minus scheduled fixture end**,
using the browser's monotonic clock and a sampled RMS threshold. It is an
approximation of end-of-utterance to received audio, not speaker-hardware
playout latency; it may differ from Pipecat's internal turn-detection timestamps.
Silence of 1.8 seconds is the heuristic for inferring response completion. The
first run records a baseline and does not enforce a latency threshold. An
evaluator model can misrecognise audio, so check the recording before
attributing a failure.

To compare Gemma 4 through LiveKit Inference with the local Ollama model:

1. Save the current server configuration and confirm the service uses the selected
   provider and model. Change `LLM_PROVIDER`, `LIVEKIT_LLM_MODEL`, or
   `OLLAMA_MODEL` in `server/.env`, as appropriate, and restart the Pipecat
   process. Restore the original configuration after the benchmark. Do not edit
   `bot.py`.
2. Run a warm-up, then repeat identical tests sequentially (e.g. 20+ runs per
   model; more for stable percentiles). Record cold and warm tests separately.
3. Set `TEST_MODEL_LABEL` to the **verified** provider and model on each
   invocation. Keep STT/TTS providers and models, prompts, hardware, fixture
   hash, evaluator, browser version and background load constant. Since the
   hosted and local routes differ in network and hosting, treat the results as
   full-path comparisons, not model-only performance claims.
4. Compare pass rate, median/p95 onset latency, failure count, and audio correctness;
   retain failed runs instead of discarding their timings. Record memory pressure
   and thermal/load conditions separately. Never pool unmatched test conditions.

## What has and hasn't been verified

The browser and evaluator still need to be run against the intended live Pipecat
configuration before treating their scores as a benchmark. The evaluator unit
tests cover audio conversion and timing-based trimming. The suite remains a
starter baseline: it does not cover LiveKit runtime automation, barge-in,
noise/accent variation, soak testing or statistically meaningful model
comparisons.

## Technical references

- https://playwright.dev/python/docs/api/class-page#page-add-init-script
- https://playwright.dev/python/docs/api/class-browsercontext#browser-context-grant-permissions
- https://developer.mozilla.org/en-US/docs/Web/API/AudioContext/createMediaStreamDestination
- https://developer.mozilla.org/en-US/docs/Web/API/RTCPeerConnection/track_event
- https://developer.mozilla.org/en-US/docs/Web/API/MediaRecorder/stop
- https://github.com/SYSTRAN/faster-whisper
- https://docs.pipecat.ai/client/concepts/choosing-a-transport
- https://docs.pipecat.ai/api-reference/server/rtvi/rtvi-observer
- https://deepeval.com/docs/evaluation-voice
- https://deepeval.com/docs/metrics-transcription-accuracy
- https://deepeval.com/integrations/models/ollama
