"""Translates local-dialect voice commands into minimal, deep-link-accelerated mobile plans."""

import json
import logging
import os
from typing import Any, Literal

from google import genai
from google.genai import types
from pydantic import BaseModel, Field

logger = logging.getLogger(__name__)


class SubTaskPlan(BaseModel):
    """A single atomic mobile sub-task compiled from user speech."""

    goal: str = Field(description="Crisp, unambiguous English UI instruction for the phone agent.")
    app_package: str | None = Field(default=None, description="Target Android package name if known.")
    deep_link: str | None = Field(
        default=None,
        description="Optional Android Intent URI (e.g. geo:0,0?q=..., https://wa.me/..., tel:...) to skip navigation.",
    )
    risk_level: Literal["low", "high"] = Field(
        description="low for read/check/timer/mute; high for sending messages, booking rides, ordering, or payments."
    )
    confirmation_prompt: str | None = Field(
        default=None,
        description="Short 1-sentence confirmation question in the user's spoken language if risk_level is high.",
    )
    max_steps: int = Field(default=12, ge=8, le=25)


class CompiledIntentPlan(BaseModel):
    """Full compiled plan for a user's voice command."""

    user_language: str = Field(description="Detected language/dialect (e.g., Hinglish, Hindi, English).")
    subtasks: list[SubTaskPlan] = Field(min_length=1, max_length=5)


class IntentCompiler:
    """Uses Gemini Flash to compile vague dialect utterances into fast mobile action plans."""

    FALLBACK_MODELS = ("gemini-2.5-flash", "gemini-2.5-flash-lite", "gemini-3-flash-preview")

    def __init__(self, model: str = "gemini-2.5-flash") -> None:
        self.model = model
        self._client: genai.Client | None = None

    def _get_client(self) -> genai.Client:
        if self._client is None:
            api_key = os.getenv("GEMINI_API_KEY") or os.getenv("GOOGLE_API_KEY")
            self._client = genai.Client(api_key=api_key)
        return self._client

    async def _generate_with_fallback(self, contents: str, config: types.GenerateContentConfig) -> Any:
        client = self._get_client()
        candidates = [self.model, *(m for m in self.FALLBACK_MODELS if m != self.model)]
        last_exc: Exception | None = None
        for model_name in candidates:
            try:
                return await client.aio.models.generate_content(
                    model=model_name,
                    contents=contents,
                    config=config,
                )
            except Exception as exc:  # noqa: BLE001
                last_exc = exc
                logger.warning("Model %s failed (%s); trying fallback...", model_name, exc)
        assert last_exc is not None
        raise last_exc

    async def compile_command(self, utterance: str, installed_apps_summary: str) -> CompiledIntentPlan:
        """Compile a natural dialect command into minimal English UI sub-tasks."""
        system_instruction = (
            "You are the Intent Compiler for a hands-free Android Voice OS.\n"
            "The user may speak in Hindi, Hinglish, regional Indian dialects, or casual English, "
            "and may NOT mention app names.\n"
            "Your job:\n"
            "1. Infer the user's exact intent and pick the best installed app from the list below.\n"
            "2. Break multi-part commands into minimal sequential subtasks (usually 1-3 subtasks).\n"
            "3. Write each subtask's `goal` as a crisp, direct English UI instruction.\n"
            "4. Include a `deep_link` URI whenever possible to skip home-screen taps.\n"
            "5. Classify `risk_level`: 'high' ONLY if it sends a message/email, books a ride, places an order, "
            "or initiates a payment; otherwise 'low'.\n\n"
            f"Installed app defaults on this phone:\n{installed_apps_summary}"
        )

        response = await self._generate_with_fallback(
            contents=utterance,
            config=types.GenerateContentConfig(
                system_instruction=system_instruction,
                response_mime_type="application/json",
                response_schema=CompiledIntentPlan,
                temperature=0.1,
            ),
        )
        data = json.loads(response.text)
        return CompiledIntentPlan.model_validate(data)

    async def summarize_for_voice(self, utterance: str, user_language: str, outcomes: list[str]) -> str:
        """Compress execution outcomes into a single natural spoken sentence (no logs/UI jargon)."""
        prompt = (
            f"User asked ({user_language}): {utterance}\n"
            f"Raw action outcomes: {outcomes}\n\n"
            "Reply in 1 short, natural spoken sentence in the user's same language/dialect. "
            "NEVER mention step numbers, tap_element, swipe, package names, or raw logs."
        )
        response = await self._generate_with_fallback(
            contents=prompt,
            config=types.GenerateContentConfig(temperature=0.3),
        )
        return (response.text or "Done.").strip()
