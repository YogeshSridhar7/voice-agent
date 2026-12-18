# Voice Agent

This glossary defines the terms used to distinguish the voice-agent framework from the services that provide model inference.

## Language

**Voice-agent framework**:
The software that coordinates a voice conversation, including its session state, audio flow and model calls.
_Avoid_: Inference provider

**Inference provider**:
A service that runs a selected model and returns its output to the voice-agent framework.
_Avoid_: Voice-agent framework

**LiveKit Inference**:
LiveKit's hosted service for running speech and language models; it can provide inference to a Pipecat application without using the LiveKit Agents framework.
_Avoid_: LiveKit Agents, when referring to the hosted model service
