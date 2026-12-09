# Voice Agent

A local-first, real-time voice-agent prototype built with Python and Pipecat. It connects a browser microphone to a cascaded speech pipeline:

**SmallWebRTC -> Silero VAD and MLX Whisper -> Qwen3 through Ollama -> Kokoro text-to-speech -> browser audio**

The project demonstrates local speech-to-text (STT), large language model (LLM) integration, text-to-speech (TTS), realtime WebRTC transport, and practical voice-AI quality engineering. It is a working prototype, not a production-ready service; latency, transcription accuracy, security, and concurrent capacity have not yet been formally benchmarked.

## Project summary

I built and locally ran this browser-based voice agent on Apple Silicon, integrating speech recognition, language-model inference, and speech synthesis as replaceable pipeline components. I also investigated dependency and model-format issues and documented the architecture, failure modes, and next verification steps.

**Skills demonstrated:** Python 3.12, Pipecat, WebRTC, speech recognition, LLM integration, text-to-speech, Ollama, Qwen3, MLX Whisper, Kokoro, Silero VAD, local inference, dependency management with uv, technical documentation, and test planning.

The integration and local conversation are implemented. The proposed regression suite and quantitative quality targets are future work, not reported results.

## Requirements

- macOS on Apple Silicon for the MLX Whisper backend
- Python 3.12 and [uv](https://docs.astral.sh/uv/)
- [Ollama](https://ollama.com/) with the `qwen3:8b` model
- A working microphone and browser with microphone access

The first run may download model files and needs an internet connection. Ollama runs locally; no hosted inference API key is required for the configured stack.

## Run locally

From the repository root:

```bash
cd server
uv sync --locked
cp .env.example .env
```

Review `server/.env` and set the model and voice values for your machine. Keep this local file private; it is git-ignored. In a separate terminal, start Ollama and make sure the configured model is available:

```bash
ollama serve
```

If needed, open another terminal and download the model once:

```bash
ollama pull qwen3:8b
ollama list
```

Then, from `server/`, start the Pipecat runtime:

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
it does not use the local Whisper/Ollama/Kokoro stack.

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

# Check that the selected Pipecat service integrations import
uv run python -c "from pipecat.services.whisper.stt import WhisperSTTServiceMLX; from pipecat.services.ollama.llm import OLLamaLLMService; from pipecat.services.kokoro.tts import KokoroTTSService; print('Voice service imports OK')"

# Check local Ollama availability and model inventory
curl -fsS http://localhost:11434/api/tags

# Exercise the configured model directly
ollama run qwen3:8b "Reply in one short sentence."

# Run the configured linter
uv run ruff check .
```

The import check verifies installed dependencies, not model downloads or audio. `ollama run` verifies Ollama and Qwen3, not the complete Pipecat pipeline. The browser conversation is the end-to-end manual smoke test. There is not yet an automated conversation regression suite in this repository.

## Documentation

- [Portfolio case study](docs/Voice-Agent-Portfolio.html) - architecture, implementation decisions, failure analysis, evaluation plan, and production-hardening roadmap.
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
