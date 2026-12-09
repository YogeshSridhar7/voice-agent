"""LiveKit Agents runtime using LiveKit Inference."""

import os
from pathlib import Path

from dotenv import load_dotenv
from livekit import agents
from livekit.agents import Agent, AgentServer, AgentSession, TurnHandlingOptions, inference

from voice_agent.prompts import GREETING_INSTRUCTIONS, SYSTEM_INSTRUCTIONS

load_dotenv(Path(__file__).resolve().parents[2] / ".env", override=True)

server = AgentServer()


class VoiceAssistant(Agent):
    def __init__(self) -> None:
        super().__init__(instructions=SYSTEM_INSTRUCTIONS)


@server.rtc_session(agent_name="voice-agent-livekit")
async def livekit_agent(ctx: agents.JobContext) -> None:
    session = AgentSession(
        stt=inference.STT(
            model=os.getenv("LIVEKIT_STT_MODEL", "deepgram/flux-general-en"),
            language="en",
        ),
        llm=inference.LLM(
            model=os.getenv("LIVEKIT_LLM_MODEL", "google/gemma-4-31b-it"),
        ),
        tts=inference.TTS(
            model=os.getenv("LIVEKIT_TTS_MODEL", "deepgram/aura-2"),
            voice=os.getenv("LIVEKIT_TTS_VOICE", "athena"),
            language="en",
        ),
        turn_handling=TurnHandlingOptions(
            turn_detection=inference.TurnDetector(),
        ),
    )

    await session.start(
        room=ctx.room,
        agent=VoiceAssistant(),
    )
    await session.generate_reply(instructions=GREETING_INSTRUCTIONS)


def _validate_livekit_environment() -> None:
    missing = [
        name
        for name in ("LIVEKIT_URL", "LIVEKIT_API_KEY", "LIVEKIT_API_SECRET")
        if not os.getenv(name)
    ]
    if missing:
        missing_list = ", ".join(missing)
        raise RuntimeError(
            f"Missing LiveKit configuration: {missing_list}. "
            "Set these values in server/.env before starting the LiveKit runtime."
        )


if __name__ == "__main__":
    _validate_livekit_environment()
    agents.cli.run_app(server)
