"""Gemini Live API bidirectional voice session with auto end-of-speech VAD & barge-in."""

import asyncio
import logging
import os
import time
from typing import Any

from google import genai
from google.genai import types

from src.brain.orchestrator import VoiceOSOrchestrator
from src.voice.audio_io import AudioStreamIO

logger = logging.getLogger(__name__)

LIVE_SYSTEM_INSTRUCTION = (
    "You are Phone OS for Voice, an ambient hands-free Android assistant. "
    "The user may speak in Hindi, Hinglish, regional dialects, or English. "
    "Always reply concisely in 1 short spoken sentence in the user's same language. "
    "NEVER read raw logs, step numbers, or verbose UI text aloud. "
    "When the user wants to do anything on their phone, call `execute_voice_command` with their request. "
    "When `awaiting_confirmation` is true, ask the confirmation question clearly and wait for the user "
    "to say confirm (`confirm_pending_action`) or cancel (`cancel_pending_action`)."
)

CHUNK_DURATION_S = 512 / 16000  # 32 ms
SILENCE_TIMEOUT_S = 1.2         # End turn after 1.2s of silence following speech


class GeminiLiveVoiceSession:
    """Streams earbuds/mic audio to Gemini Live API and executes phone tools."""

    def __init__(
        self,
        orchestrator: VoiceOSOrchestrator,
        model: str = "gemini-live-1",
    ) -> None:
        self.orchestrator = orchestrator
        self.model = model
        self._client = genai.Client(
            api_key=os.getenv("GEMINI_API_KEY") or os.getenv("GOOGLE_API_KEY"),
            http_options={"api_version": "v1beta"},
        )
        self.notification_queue: asyncio.Queue[str] = asyncio.Queue()

    async def notify_user(self, brief: str) -> None:
        """Queue a proactive 1-sentence notification brief to whisper to the user."""
        await self.notification_queue.put(brief)

    async def run(self) -> None:
        """Run the bidirectional Gemini Live voice loop."""
        audio = AudioStreamIO()
        audio.start()

        tools = [
            types.Tool(
                function_declarations=[
                    types.FunctionDeclaration(
                        name="execute_voice_command",
                        description="Compile and run a user's voice request on their Android phone.",
                        parameters=types.Schema(
                            type=types.Type.OBJECT,
                            properties={"utterance": types.Schema(type=types.Type.STRING)},
                            required=["utterance"],
                        ),
                    ),
                    types.FunctionDeclaration(
                        name="confirm_pending_action",
                        description="Confirm and execute the staged high-risk phone action.",
                    ),
                    types.FunctionDeclaration(
                        name="cancel_pending_action",
                        description="Cancel the staged high-risk phone action.",
                    ),
                ]
            )
        ]

        config = types.LiveConnectConfig(
            response_modalities=["AUDIO"],
            system_instruction=LIVE_SYSTEM_INSTRUCTION,
            tools=tools,
        )

        logger.info("Connecting to Gemini Live (%s)...", self.model)
        try:
            while True:
                try:
                    async with self._client.aio.live.connect(model=self.model, config=config) as session:
                        logger.info("Gemini Live voice session active. Speak now (auto-sends after 1.2s silence)...")
                        send_mic = asyncio.create_task(self._mic_loop(session, audio))
                        send_notifs = asyncio.create_task(self._notification_loop(session))
                        recv = asyncio.create_task(self._receive_loop(session, audio))
                        try:
                            await asyncio.gather(send_mic, send_notifs, recv)
                        finally:
                            for task in (send_mic, send_notifs, recv):
                                task.cancel()
                except asyncio.CancelledError:
                    raise
                except Exception as exc:  # noqa: BLE001
                    logger.warning("Gemini Live session reconnecting (%s)...", exc)
                    await asyncio.sleep(1.5)
        finally:
            audio.stop()

    async def _mic_loop(self, session: Any, audio: AudioStreamIO) -> None:
        # Calibrate ambient noise floor over the first ~0.5s
        calibration_samples: list[float] = []
        for _ in range(15):
            _, rms = await audio.mic_queue.get()
            calibration_samples.append(rms)

        noise_floor = sum(calibration_samples) / max(len(calibration_samples), 1)
        speech_threshold = max(noise_floor * 2.2, 120.0)
        logger.info("Mic #%s calibrated (noise_floor=%.1f, threshold=%.1f)", audio.input_device, noise_floor, speech_threshold)
        if noise_floor == 0.0:
            logger.warning("Mic RMS is 0.0! Check that your Windows microphone is not muted.")

        is_speaking = False
        last_voice_time = 0.0

        while True:
            chunk, rms = await audio.mic_queue.get()
            now = time.monotonic()

            if rms >= speech_threshold:
                if not is_speaking:
                    is_speaking = True
                    logger.info("[Speaking detected...]")
                last_voice_time = now
                await session.send_realtime_input(
                    audio=types.Blob(data=chunk, mime_type="audio/pcm;rate=16000")
                )
            elif is_speaking:
                # Keep streaming brief trailing audio until silence timeout hits
                await session.send_realtime_input(
                    audio=types.Blob(data=chunk, mime_type="audio/pcm;rate=16000")
                )
                if (now - last_voice_time) >= SILENCE_TIMEOUT_S:
                    is_speaking = False
                    logger.info("[Silence detected -> Sending turn to Gemini...]")
                    await session.send_realtime_input(audio_stream_end=True)

    async def _notification_loop(self, session: Any) -> None:
        while True:
            brief = await self.notification_queue.get()
            await session.send_client_content(
                turns=types.Content(
                    role="user",
                    parts=[types.Part(text=f"[Background notification — summarize in 1 short sentence]: {brief}")],
                ),
                turn_complete=True,
            )

    async def _receive_loop(self, session: Any, audio: AudioStreamIO) -> None:
        async for response in session.receive():
            server_content = getattr(response, "server_content", None)
            if server_content:
                if getattr(server_content, "interrupted", False):
                    logger.info("[Interrupted by user]")
                    audio.flush_output()
                    continue
                model_turn = getattr(server_content, "model_turn", None)
                if model_turn:
                    for part in model_turn.parts:
                        if part.inline_data and part.inline_data.data:
                            audio.enqueue_output(part.inline_data.data)
                if getattr(server_content, "turn_complete", False):
                    logger.info("[Ready - Listening...]")

            tool_call = getattr(response, "tool_call", None)
            if tool_call:
                asyncio.create_task(self._handle_tool_calls(session, tool_call))

    async def _handle_tool_calls(self, session: Any, tool_call: Any) -> None:
        responses: list[types.FunctionResponse] = []
        for fn in tool_call.function_calls:
            args = fn.args or {}
            logger.info("Tool call: %s(%s)", fn.name, args)
            try:
                if fn.name == "execute_voice_command":
                    reply = await self.orchestrator.handle_utterance(str(args.get("utterance", "")))
                elif fn.name == "confirm_pending_action":
                    reply = await self.orchestrator.confirm_pending()
                elif fn.name == "cancel_pending_action":
                    reply = self.orchestrator.cancel_pending()
                else:
                    continue
                spoken_text = reply.spoken_text
                awaiting = reply.awaiting_confirmation
            except Exception as exc:  # noqa: BLE001
                logger.exception("Tool %s failed", fn.name)
                spoken_text = "Sorry, I ran into a temporary error. Please try again."
                awaiting = False

            logger.info("Tool result -> %s", spoken_text)
            responses.append(
                types.FunctionResponse(
                    id=fn.id,
                    name=fn.name,
                    response={
                        "spoken_text": spoken_text,
                        "awaiting_confirmation": awaiting,
                    },
                )
            )

        if responses:
            await session.send_tool_response(function_responses=responses)
