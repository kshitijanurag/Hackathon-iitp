"""End-to-end test for VoiceOSOrchestrator on the connected Android phone."""

import asyncio
import os

from dotenv import load_dotenv

from src.brain.orchestrator import VoiceOSOrchestrator


async def main() -> None:
    load_dotenv()
    if os.getenv("GEMINI_API_KEY"):
        os.environ["GOOGLE_API_KEY"] = os.environ["GEMINI_API_KEY"]

    orchestrator = VoiceOSOrchestrator()
    await orchestrator.initialize()
    print("Category defaults:", orchestrator.registry.category_defaults)

    utterance = "Bhai phone ki battery check karke batao"
    print(f"Utterance: {utterance}")
    reply = await orchestrator.handle_utterance(utterance)
    print(f"Spoken reply: {reply.spoken_text}")
    print(f"Awaiting confirmation: {reply.awaiting_confirmation}")


if __name__ == "__main__":
    asyncio.run(main())
