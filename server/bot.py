"""Compatibility entry point for the Pipecat runtime."""

from runtimes.pipecat.agent import bot, main, run_bot

__all__ = ["bot", "main", "run_bot"]

if __name__ == "__main__":
    main()
