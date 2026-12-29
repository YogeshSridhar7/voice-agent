# Voice Agent

A real-time voice-agent prototype built with Python and Pipecat. It connects browser audio or an inbound Twilio phone call to a cascaded speech pipeline:

**Browser/WebRTC or Twilio Media Streams -> Silero VAD and Deepgram STT (default; MLX Whisper optional) -> Gemma 4 through LiveKit Inference (default) or Qwen3 through Ollama -> Cartesia TTS (default; Kokoro optional) -> browser or phone audio**

The project demonstrates configurable speech-to-text (STT) and text-to-speech (TTS), hosted or local LLM inference, realtime WebRTC transport, and practical voice-AI quality engineering. It is a working prototype, not a production-ready service; latency, transcription accuracy, security, and concurrent capacity have not yet been formally benchmarked.

## Project summary

I built and locally ran this browser-based voice agent on Apple Silicon, integrating selectable hosted or local STT, TTS, and LLM providers. I also investigated dependency and model-format issues and documented the architecture, failure modes, and next verification steps.

**Skills demonstrated:** Python 3.12, Pipecat, WebRTC, speech recognition, LLM integration, text-to-speech, Deepgram, Cartesia, LiveKit Inference, Gemma 4, Ollama, Qwen3, MLX Whisper, Kokoro, Silero VAD, dependency management with uv, technical documentation, and test planning.

The previous Pipecat conversation was exercised with Ollama. The selectable LiveKit Inference/Gemma profile is now implemented; a credentialed browser run and comparative performance results are still pending.

## Requirements

- Python 3.12 and [uv](https://docs.astral.sh/uv/)
- Deepgram API key and Cartesia API key plus a Cartesia voice ID for the default Pipecat STT/TTS profile
- For phone testing: a Voice-capable Twilio number, Twilio Account SID/Auth Token, and an ngrok account for a temporary local tunnel
- A [LiveKit Cloud](https://cloud.livekit.io/) project with an API key and secret (default Pipecat LLM profile), or Ollama with `qwen3:8b` if using the local profile
- A working microphone and browser with microphone access

The default Pipecat speech services use Deepgram and Cartesia over the internet. To use the optional local MLX Whisper STT instead, use macOS on Apple Silicon; Kokoro remains available as a local TTS alternative. The default Gemma 4 LLM is hosted by LiveKit Inference and requires LiveKit credentials; Ollama remains available as a local alternative.

## Run locally

From the repository root:

```bash
cd server
uv sync --locked
cp .env.example .env
```

Review `server/.env` and set the provider, model, and voice values. Keep this local file private; it is git-ignored. `LLM_PROVIDER=livekit` is the default and uses Gemma 4 through LiveKit Inference. Set the credentials in the same file:

```bash
STT_PROVIDER=deepgram
DEEPGRAM_API_KEY=your_deepgram_api_key
DEEPGRAM_STT_MODEL=nova-3-general

TTS_PROVIDER=cartesia
CARTESIA_API_KEY=your_cartesia_api_key
CARTESIA_TTS_MODEL=sonic-3.6
CARTESIA_VOICE_ID=your_cartesia_voice_id

LLM_PROVIDER=livekit
LIVEKIT_LLM_MODEL=google/gemma-4-31b-it
LIVEKIT_API_KEY=your_livekit_api_key
LIVEKIT_API_SECRET=your_livekit_api_secret

TWILIO_ACCOUNT_SID=your_twilio_account_sid
TWILIO_AUTH_TOKEN=your_twilio_auth_token
```

Choose a voice ID from your Cartesia account. STT/TTS provider and model
selection is configuration-only; set `STT_PROVIDER=whisper` with
`WHISPER_MODEL`, or `TTS_PROVIDER=kokoro` with `KOKORO_VOICE_ID`, to use the
local alternatives. Restart the Pipecat process after changing these settings.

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

## Receive Twilio phone calls (local testing)

The Pipecat runner provides the Twilio Media Streams WebSocket and returns the
TwiML needed to connect a call. You do not need to deploy a separate Twilio
webhook application or create a TwiML Bin. A public HTTPS/WSS tunnel is required
because Twilio cannot connect to your laptop's `localhost`. Keep the tunnel
temporary and only open while testing.

1. Put your Twilio Account SID and Auth Token in `server/.env`. Find them in the
   Twilio Console under **Account Info**. Do not send these credentials in chat.
2. Install ngrok and configure the authtoken from your ngrok dashboard:

   ```bash
   brew install ngrok/ngrok/ngrok
   ngrok config add-authtoken YOUR_NGROK_AUTHTOKEN
   ```

3. In Terminal 1, start the public tunnel and note its HTTPS hostname:

   ```bash
   ngrok http 7860
   ```

4. In Terminal 2, from `server/`, start the Pipecat runner in Twilio mode. Use
   the hostname only for `-x`—no scheme or trailing slash:

   ```bash
   uv run python -m runtimes.pipecat.agent -t twilio -x YOUR_NGROK_HOSTNAME
   ```

   The runner serves Twilio-compatible XML at `https://YOUR_NGROK_HOSTNAME/`
   and accepts the bidirectional media stream at `/ws`.
5. In Twilio Console, open **Phone Numbers → Manage → Active numbers**, select
   your Voice-capable number, then under **Voice configuration** set **A call
   comes in** to **Webhook**, enter
   `https://YOUR_NGROK_HOSTNAME/`, select **HTTP POST**, and save.
6. Call the Twilio number from your phone. The agent should answer and begin the
   greeting; speak normally to converse.

For a quick endpoint check, run this while both the tunnel and agent are up:

```bash
curl -i -X POST https://YOUR_NGROK_HOSTNAME/
```

The response should be XML containing `<Connect><Stream .../ws>`. A
`-t twilio` run is for phone calls and does not serve the WebRTC Playground at
the same time; stop it and start the normal runtime command when returning to
browser testing. Stop the agent and tunnel after the call. For a permanent
number endpoint, deploy the bot to a host with stable public HTTPS/WSS rather
than leaving a development tunnel running.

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

# Check the selected and optional Pipecat service integrations import
uv run python -c "from livekit import api; from pipecat.services.deepgram.stt import DeepgramSTTService; from pipecat.services.cartesia.tts import CartesiaTTSService; from pipecat.services.whisper.stt import WhisperSTTServiceMLX; from pipecat.services.openai.llm import OpenAILLMService; from pipecat.services.ollama.llm import OLLamaLLMService; from pipecat.services.kokoro.tts import KokoroTTSService; print('Voice service imports OK')"

# Run the configured linter
uv run ruff check .
```

The import check verifies installed dependencies, not hosted inference or audio.
Deepgram and Cartesia credentials plus the Cartesia voice ID are required for
the default speech profile. LiveKit credentials are required for an actual
Gemma request; Ollama must be running to test the local profile.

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
Performance comparisons should use the same fixture, prompt, STT/TTS provider
and model, label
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
