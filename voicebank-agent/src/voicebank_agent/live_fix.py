"""Workarounds for google-adk 2.15 with Gemini 2.5 native-audio Live models.

Imported once from voicebank_agent/__init__.py.

1. Tool-call deadlock: for non-3.x models ADK holds a tool call back until Gemini
   sends turn_complete. If Gemini is itself waiting for the tool result, neither
   side moves: no tool runs, no audio, no error. We release the call immediately.
2. Mic audio: ADK sends it in the deprecated `media_chunks` field. We send it in
   the `audio` field instead.
3. Optional latency setting: if the env var LIVE_THINKING_BUDGET is set (0 turns
   thinking off), it is sent with native-audio sessions. Unset means no change.
"""

from __future__ import annotations

import contextlib
import logging
import os
from array import array

from google.adk.models.gemini_llm_connection import GeminiLlmConnection
from google.adk.models.google_llm import Gemini
from google.genai import types

logger = logging.getLogger(__name__)

LEVEL_LOG_EVERY = 30  # mic frames (100 ms each), so one line every 3 seconds


def _log_mic_level(connection, data: bytes) -> None:
    """Logs the loudest sample sent to Gemini, to tell speech apart from silence."""
    samples = array("h")
    samples.frombytes(data[: len(data) // 2 * 2])
    frames = getattr(connection, "_vb_frames", 0) + 1
    peak = max(getattr(connection, "_vb_peak", 0), max(map(abs, samples), default=0))
    if frames % LEVEL_LOG_EVERY == 0:
        logger.info("mic -> Gemini: frames=%d peak=%d (max 32768)", frames, peak)
        peak = 0
    connection._vb_frames, connection._vb_peak = frames, peak


class _ReleaseToolCalls:
    """Session proxy: ends ADK's receive turn right after a tool call."""

    def __init__(self, session):
        self._session = session
        self.added_turn_complete = False

    def __getattr__(self, name):
        return getattr(self._session, name)

    async def receive(self):
        async for message in self._session.receive():
            yield message
            content = message.server_content
            if message.tool_call and not (content and content.turn_complete):
                self.added_turn_complete = True
                yield types.LiveServerMessage(
                    server_content=types.LiveServerContent(turn_complete=True)
                )
                return


def _apply_thinking_budget(llm_request) -> None:
    raw = os.getenv("LIVE_THINKING_BUDGET", "").strip()
    if not raw or "native-audio" not in (llm_request.model or ""):
        return
    try:
        budget = int(raw)
    except ValueError:
        logger.warning("LIVE_THINKING_BUDGET=%r is not a number; ignored", raw)
        return
    llm_request.config.thinking_config = types.ThinkingConfig(thinking_budget=budget)
    logger.info("Live thinking budget set to %d", budget)


def apply() -> None:
    if getattr(GeminiLlmConnection, "_voicebank_patched", False):
        return
    original_receive = GeminiLlmConnection.receive
    original_send_realtime = GeminiLlmConnection.send_realtime
    original_connect = Gemini.connect

    async def receive(self):
        if self._is_gemini_3_x_live:  # ADK already handles these correctly
            async for response in original_receive(self):
                yield response
            return
        if not isinstance(self._gemini_session, _ReleaseToolCalls):
            self._gemini_session = _ReleaseToolCalls(self._gemini_session)
        proxy = self._gemini_session
        async for response in original_receive(self):
            if response.turn_complete and proxy.added_turn_complete:
                proxy.added_turn_complete = False  # ours, not Gemini's: hide it
                continue
            yield response

    async def send_realtime(self, input):
        if isinstance(input, types.Blob) and (input.mime_type or "").startswith("audio/"):
            await self._gemini_session.send_realtime_input(audio=input)
            _log_mic_level(self, input.data or b"")
            return
        await original_send_realtime(self, input)

    @contextlib.asynccontextmanager
    async def connect(self, llm_request):
        _apply_thinking_budget(llm_request)
        async with original_connect(self, llm_request) as connection:
            yield connection

    Gemini.connect = connect
    GeminiLlmConnection.receive = receive
    GeminiLlmConnection.send_realtime = send_realtime
    GeminiLlmConnection._voicebank_patched = True
    logger.info("VoiceBank Live API workarounds applied")


apply()