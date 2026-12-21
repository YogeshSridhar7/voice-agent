# Voice Agent

A real-time voice-agent prototype built with Python and Pipecat. It connects a browser microphone to a cascaded speech pipeline:

**SmallWebRTC -> Silero VAD and local MLX Whisper -> Gemma 4 through LiveKit Inference (default) or Qwen3 through Ollama -> local Kokoro text-to-speech -> browser audio**

The project demonstrates local speech-to-text (STT) and speech synthesis, configurable hosted or local LLM inference, realtime WebRTC transport, and practical voice-AI quality engineering. It is a working prototype, not a production-ready service; latency, transcription accuracy, security, and concurrent capacity have not yet been formally benchmarked.

## Project summary

I built and locally ran this browser-based voice agent on Apple Silicon, integrating local speech recognition and synthesis with interchangeable LiveKit Inference and Ollama LLM providers. I also investigated dependency and model-format issues and documented the architecture, failure modes, and next verification steps.

**Skills demonstrated:** Python 3.12, Pipecat, WebRTC, speech recognition, LLM integration, text-to-speech, LiveKit Inference, Gemma 4, Ollama, Qwen3, MLX Whisper, Kokoro, Silero VAD, dependency management with uv, technical documentation, and test planning.

The previous Pipecat conversation was exercised with Ollama. The selectable LiveKit Inference/Gemma profile is now implemented; a credentialed browser run and comparative performance results are still pending.

## Requirements

- macOS on Apple Silicon for the MLX Whisper backend
- Python 3.12 and [uv](https://docs.astral.sh/uv/)
- A [LiveKit Cloud](https://cloud.livekit.io/) project with an API key and secret (default Pipecat LLM profile), or Ollama with `qwen3:8b` if using the local profile
- A working microphone and browser with microphone access

The first run may download local model files and needs internet access. The default Gemma 4 LLM is hosted by LiveKit Inference and requires LiveKit credentials; Ollama remains available as a local alternative.

## Run locally

From the repository root:

```bash
cd server
uv sync --locked
cp .env.example .env
```

Review `server/.env` and set the provider, model, and voice values. Keep this local file private; it is git-ignored. `LLM_PROVIDER=livekit` is the default and uses Gemma 4 through LiveKit Inference. Set the credentials in the same file:

```bash
LLM_PROVIDER=livekit
LIVEKIT_LLM_MODEL=google/gemma-4-31b-it
LIVEKIT_API_KEY=your_livekit_api_key
LIVEKIT_API_SECRET=your_livekit_api_secret
```

To compare against the original local Ollama profile, change the settings in `server/.env` and ensure Ollama is running with the selected model:

```bash
LLM_PROVIDER=ollama
OLLAMA_MODEL=qwen3:8b
OLLAMA_BASE_URL=http://localhost:11434/v1
```

```bash
ollama serve
ollama pull qwen3:8b
ollama list
```

Restart the Pipecat process after changing provider or model settings. Then, from `server/`, start the runtime:

```bash
uv run python -m runtimes.pipecat.agent
```

The existing `uv run bot.py` command remains as a compatibility launcher.
In another terminal on macOS, open the Pipecat browser client:

```bash
open http://localhost:7860/client/
```

Allow microphone access and try a short conversation. Keep the bot bound to
localhost; this development setup is not intended for public exposure.

## Optional LiveKit runtime

The repository also includes a separate LiveKit Agents runtime. It shares the
assistant instructions with the Pipecat runtime, but uses its own room/session
lifecycle and LiveKit Inference models: Deepgram Flux STT, Gemma 4 LLM, and
Deepgram Aura-2 TTS. This profile sends inference requests to hosted services;
it uses a LiveKit-managed room/session. The Pipecat runtime can independently
use LiveKit Inference for its LLM while retaining local Whisper STT and Kokoro
TTS.

Create or link a LiveKit Cloud project, then add its URL, API key, and API secret
to `server/.env`. Do not commit credentials. From `server/`, install the optional
runtime dependencies and start the worker:

```bash
uv sync --locked --group livekit
uv run --locked --group livekit python -m runtimes.livekit.agent dev
```

Open the project's LiveKit Agent Console (the dev runner prints its console
link; alternatively, open [LiveKit Cloud](https://cloud.livekit.io/) and
launch the console for your project) and start a session. The existing
Pipecat Playground and its Playwright smoke test only exercise the Pipecat
runtime; the LiveKit runtime currently uses the Agent Console for manual testing.
LiveKit credentials and hosted inference are required for an actual session.
The model choices can be changed with `LIVEKIT_STT_MODEL`, `LIVEKIT_LLM_MODEL`,
`LIVEKIT_TTS_MODEL`, and `LIVEKIT_TTS_VOICE`. See the [LiveKit Inference
documentation](https://docs.livekit.io/agents/models/inference/) and [Agent
Console guide](https://docs.livekit.io/testing/agent-console/).

## Verify the setup

Run these from `server/`:

```bash
# Check Python syntax
uv run python -m compileall -q bot.py runtimes voice_agent

# Check the selected Pipecat service integrations import
uv run python -c "from livekit import api; from pipecat.services.whisper.stt import WhisperSTTServiceMLX; from pipecat.services.openai.llm import OpenAILLMService; from pipecat.services.ollama.llm import OLLamaLLMService; from pipecat.services.kokoro.tts import KokoroTTSService; print('Voice service imports OK')"

# Run the configured linter
uv run ruff check .
```

The import check verifies installed dependencies, not hosted inference or audio.
LiveKit credentials are required for an actual Gemma request; Ollama must be
running to test the local profile.

For the recorded-audio end-to-end test, run the Pipecat agent in one terminal,
then run these commands from the repository root in another:

```bash
cd tests
uv sync
uv run playwright install chromium
uv run python scripts/make_fixture.py
uv run pytest e2e/test_voice_conversation.py -v -s \
  --html=reports/latest.html --self-contained-html
uv run pytest e2e/test_voice_evaluator.py -v
uv run python scripts/evaluate_voice_run.py reports/<run-id>/result.json
```

The browser test replays the recorded WAV through the real Pipecat Playground.
DeepEval then scores its captured run using the local Ollama `qwen3:8b` judge
and deterministic voice metrics; it does not change the agent's selected model.
The pytest output prints the run directory to use in the final command. See the
[test and evaluation guide](tests/README.md) for the full setup and limitations.
Performance comparisons should use the same fixture, prompt, STT and TTS, label
the provider/model, and report hosted-vs-local path results rather than
model-only claims.

## Documentation

- [Portfolio case study](docs/Voice-Agent-Portfolio.html) - architecture, implementation decisions, failure analysis, evaluation plan, and production-hardening roadmap.
- [Recorded voice tests and DeepEval](tests/README.md) - setup, replay, scoring, evidence and limitations.
- [Getting started with a Pipecat coding agent](GETTING_STARTED.md)
- [Pipecat documentation](https://docs.pipecat.ai/)

## Project layout

```text
voice-agent/
├── docs/Voice-Agent-Portfolio.html  # Technical portfolio case study
├── server/
│   ├── bot.py                       # Backwards-compatible Pipecat launcher
│   ├── runtimes/
│   │   ├── pipecat/agent.py         # Pipecat runtime
│   │   └── livekit/agent.py         # Optional LiveKit runtime
│   ├── voice_agent/prompts.py       # Shared assistant instructions
│   ├── pyproject.toml               # App dependencies and Ruff config
│   ├── uv.lock                      # Locked app dependencies
│   └── .env.example                 # Local configuration template
├── GETTING_STARTED.md               # Pipecat coding-agent guide
└── README.md
```

The app is run from `server/`; the root `main.py` is not the voice-agent entry point.
