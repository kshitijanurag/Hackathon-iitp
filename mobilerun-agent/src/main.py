"""Entrypoint for Mobilerun Voice OS (voice loop, FastAPI backend, or interactive CLI)."""

import argparse
import asyncio
import logging
import os

import uvicorn
from dotenv import load_dotenv

from src.brain.orchestrator import VoiceOSOrchestrator
from src.brain.triage import NotificationTriage
from src.mobile.portal_ws import PortalEvent, PortalStreamClient
from src.voice.live_session import GeminiLiveVoiceSession

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)


async def run_voice_mode() -> None:
    orchestrator = VoiceOSOrchestrator()
    await orchestrator.initialize()

    live = GeminiLiveVoiceSession(orchestrator=orchestrator)
    triage = NotificationTriage()

    async def on_portal_event(event: PortalEvent) -> None:
        brief = triage.ingest(event)
        if brief:
            await live.notify_user(brief)

    portal = PortalStreamClient(on_event=on_portal_event)
    await asyncio.gather(portal.run(), live.run())


async def run_cli_mode() -> None:
    orchestrator = VoiceOSOrchestrator()
    await orchestrator.initialize()
    print("Voice OS CLI ready. Type a command (or 'confirm', 'cancel', 'quit'):")

    while True:
        text = input("\nYou > ").strip()
        if not text:
            continue
        if text.lower() in {"quit", "exit"}:
            break
        if text.lower() == "confirm" and orchestrator.guardrails.has_pending:
            reply = await orchestrator.confirm_pending()
        elif text.lower() == "cancel" and orchestrator.guardrails.has_pending:
            reply = orchestrator.cancel_pending()
        else:
            reply = await orchestrator.handle_utterance(text)
        print(f"Agent > {reply.spoken_text}")
        if reply.awaiting_confirmation:
            print("(Awaiting confirmation: type 'confirm' or 'cancel')")


def main() -> None:
    load_dotenv()
    if os.getenv("GEMINI_API_KEY"):
        os.environ["GOOGLE_API_KEY"] = os.environ["GEMINI_API_KEY"]

    parser = argparse.ArgumentParser(description="Mobilerun Voice OS")
    parser.add_argument(
        "--mode",
        choices=["voice", "api", "cli"],
        default="api",
        help="voice = Gemini Live earbuds/mic; api = FastAPI+WS backend; cli = text loop",
    )
    parser.add_argument("--host", default="0.0.0.0")
    parser.add_argument("--port", type=int, default=8000)
    args = parser.parse_args()

    if args.mode == "voice":
        try:
            asyncio.run(run_voice_mode())
        except KeyboardInterrupt:
            logging.getLogger(__name__).info("Voice session stopped.")
    elif args.mode == "cli":
        try:
            asyncio.run(run_cli_mode())
        except KeyboardInterrupt:
            pass
    else:
        uvicorn.run("src.api.server:app", host=args.host, port=args.port, reload=False)


if __name__ == "__main__":
    main()
