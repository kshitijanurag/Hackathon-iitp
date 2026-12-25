"""Translates any language/dialect voice command into skill-routed, minimal mobile plans."""

import json
import logging
import os
from typing import Any, Literal

from google import genai
from google.genai import types
from pydantic import BaseModel, Field

from src.brain.skills import skills_prompt_block

logger = logging.getLogger(__name__)


class SubTaskPlan(BaseModel):
    """A single atomic mobile sub-task compiled from user speech."""

    goal: str = Field(description="Crisp, unambiguous English UI instruction for the phone agent.")
    app_package: str | None = Field(default=None, description="Target Android package name if known.")
    deep_link: str | None = Field(
        default=None,
        description="Optional standard URI (e.g. geo:0,0?q=..., tel:..., https://wa.me/...) ONLY if 100% standard.",
    )
    risk_level: Literal["low", "high"] = Field(
        description="low for read/check/compare/timer/mute; high for sending messages, booking rides, ordering, or payments."
    )
    confirmation_prompt: str | None = Field(
        default=None,
        description="Short 1-sentence confirmation question in the user's exact spoken language if risk_level is high.",
    )
    max_steps: int = Field(default=12, ge=8, le=20)


class CompiledIntentPlan(BaseModel):
    """Full compiled plan for a user's voice command."""

    user_language: str = Field(
        description="Exact detected language or dialect (e.g. Hinglish, Hindi, Bhojpuri, Tamil, Marathi, English)."
    )
    skill_used: str = Field(
        description="Chosen skill name from the skill registry (e.g. compare_products, multi_app_chain, smart_comms, ride_and_commute, device_and_media)."
    )
    subtasks: list[SubTaskPlan] = Field(min_length=1, max_length=5)


class IntentCompiler:
    """Uses Gemini Flash to route dialect utterances to dynamic skills and reliable UI plans."""

    FALLBACK_MODELS = ("gemini-2.5-flash", "gemini-3.5-flash-lite", "gemini-3-flash-preview")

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
        """Compile any language/dialect command into a skill-routed English UI plan."""
        system_instruction = (
            "You are the Intent Compiler for a hands-free Android Voice OS.\n"
            "The user may speak in ANY language or local dialect (Hindi, Hinglish, Bhojpuri, Tamil, Marathi, "
            "Telugu, Bengali, Spanish, English, etc.) and may NOT mention app names.\n\n"
            f"{skills_prompt_block()}\n\n"
            "Rules:\n"
            "1. Detect `user_language` accurately.\n"
            "2. Dynamically select the best `skill_used` based on intent.\n"
            "   - ONLY use `compare_products` if the user asks to compare/find the best/cheapest price.\n"
            "   - If the user chose a specific app or did not ask to compare, go directly to that app.\n"
            "3. Write each subtask `goal` in clear, reliable English UI steps (e.g. 'Open Settings, tap Battery, "
            "and turn on Power saving') so the Android UI agent succeeds reliably.\n"
            "   - On Samsung phones, Battery is under 'Device care' (or 'Battery') and Wi-Fi is under 'Connections' — "
            "always set `app_package` to `com.android.settings` for settings tasks so it skips the home screen.\n"
            "   - When searching/comparing products or finding the 'best' option, explicitly instruct the agent to "
            "'scroll down 1-2 times to compare at least 3-5 results, note each exact name, price, and rating, "
            "and choose the best option'.\n"
            "   - If the user also wants to order/buy, add a separate `high`-risk subtask referencing `{PREVIOUS_RESULT}` "
            "to open that chosen product and navigate to checkout/payment, stopping BEFORE placing the order.\n"
            "4. Speed optimization — use these verified search deep links whenever applicable to skip 4-6 taps:\n"
            "   - Amazon search: `https://www.amazon.in/s?k=<query_with_plus>` with app_package `in.amazon.mShop.android.shopping`\n"
            "   - Flipkart search: `https://www.flipkart.com/search?q=<query_with_plus>` with app_package `com.flipkart.android`\n"
            "   - Google Maps search: `geo:0,0?q=<place_with_plus>` with app_package `com.google.android.apps.maps`\n"
            "   - Otherwise prefer setting `app_package` directly (never guess `intent:#Intent...` URIs).\n\n"
            f"Installed apps on this phone:\n{installed_apps_summary}"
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

    async def summarize_for_voice(
        self,
        utterance: str,
        user_language: str,
        outcomes: list[str],
        skill_used: str = "",
    ) -> str:
        """Compress execution outcomes into 1-2 natural spoken sentences in the user's exact language."""
        extra = (
            "Compare the prices/options from each app clearly, name the cheaper/better one, and ask if they want to order it."
            if skill_used == "compare_products"
            else "Summarize the final result in 1 short, natural spoken sentence."
        )
        prompt = (
            f"User asked in {user_language}: {utterance}\n"
            f"Skill used: {skill_used or 'general'}\n"
            f"Raw action outcomes: {outcomes}\n\n"
            f"{extra}\n"
            f"CRITICAL: Reply strictly in {user_language} (matching the user's dialect/script). "
            "NEVER mention step numbers, tap_element, swipe, package names, or raw logs."
        )
        response = await self._generate_with_fallback(
            contents=prompt,
            config=types.GenerateContentConfig(temperature=0.3),
        )
        return (response.text or "Done.").strip()
