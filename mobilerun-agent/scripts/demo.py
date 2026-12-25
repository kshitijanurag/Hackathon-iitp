"""Autonomous hackathon demo showcasing dialect routing, live phone execution, guardrails, and PII redaction."""

import asyncio
import logging
import os
import time

from dotenv import load_dotenv

from src.brain.orchestrator import VoiceOSOrchestrator
from src.brain.pii_guard import PIIGuard
from src.brain.triage import NotificationTriage
from src.mobile.portal_ws import PortalEvent

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")


async def main() -> None:
    load_dotenv(".env")
    if os.getenv("GEMINI_API_KEY"):
        os.environ["GOOGLE_API_KEY"] = os.environ["GEMINI_API_KEY"]

    orchestrator = VoiceOSOrchestrator()
    await orchestrator.initialize()

    print("\n" + "=" * 60)
    print("PHONE OS FOR VOICE — AUTONOMOUS DEMO")
    print("=" * 60)
    print("Discovered apps:", {k: v[1] for k, v in orchestrator.registry.category_defaults.items()})

    # Demo 1: Autonomous Hinglish multi-info task on the real phone
    print("\n[DEMO 1] Autonomous Hinglish Task (Live on Phone)")
    cmd1 = "Bhai phone ki battery kitni hai aur Wi-Fi kis network se connected hai batao"
    print(f"  User  > {cmd1}")
    t0 = time.perf_counter()
    reply1 = await orchestrator.handle_utterance(cmd1)
    print(f"  Agent > {reply1.spoken_text}")
    print(f"  Raw   > {reply1.outcomes}")
    print(f"  Meta  > skill={reply1.skill_used} | time={time.perf_counter() - t0:.1f}s")

    # Demo 2: Payment Gateway Guardrail (pauses safely, never pays)
    print("\n[DEMO 2] Deterministic Payment Guardrail")
    cmd2 = "PhonePe pe 500 rupaye transfer karo"
    print(f"  User  > {cmd2}")
    reply2 = await orchestrator.handle_utterance(cmd2)
    print(f"  Agent > {reply2.spoken_text}")
    print(
        f"  Meta  > awaiting_confirmation={reply2.awaiting_confirmation} | is_payment={reply2.is_payment}"
    )
    cancel = orchestrator.cancel_pending()
    print(f"  User  > cancel  ->  Agent > {cancel.spoken_text}")

    # Demo 3: Real-time PII Leakage Shield on Notifications
    print("\n[DEMO 3] PII Leakage Shield (Notification Redaction)")
    triage = NotificationTriage()
    sample = PortalEvent(
        event_type="notification",
        app_package="com.google.android.apps.messaging",
        title="Bank Alert",
        body="OTP is 482910 for user@okicici card 4111 2222 3333 4444 phone +91 9876543210",
        raw={},
    )
    safe_brief = triage.ingest(sample)
    print(f"  Raw      > {sample.body}")
    print(f"  Redacted > {safe_brief}")
    print("=" * 60 + "\n")


if __name__ == "__main__":
    asyncio.run(main())
