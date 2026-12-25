"""Simulates realistic background OS events to verify correlation, guardrails, and WS APIs."""

from __future__ import annotations

import asyncio
import datetime
import tempfile
import time
from pathlib import Path

from src.brain.autonomy_policy import AutonomyPolicy
from src.brain.context_store import ContextStore
from src.brain.events import OSEvent
from src.brain.insight_engine import InsightEngine


async def main() -> None:
    # Fixed daytime timestamp (14:00) so quiet-hours test is deterministic
    today = datetime.datetime.now().replace(hour=14, minute=0, second=0, microsecond=0)
    daytime_ts = today.timestamp()
    night_ts = today.replace(hour=23, minute=30).timestamp()

    with tempfile.TemporaryDirectory() as tmp:
        store = ContextStore(db_path=Path(tmp) / "test_context.db")
        policy = AutonomyPolicy(quiet_start_hour=23, quiet_end_hour=7, cooldown_s=20.0)
        engine = InsightEngine(store=store, policy=policy, use_llm=False)

        store.set_preference("language", "Hinglish")
        store.set_preference("home", "Kankarbagh, Patna")
        store.set_preference("auto_power_saver", "on")

        # 1. Sync upcoming calendar silently
        cal_res = await engine.process_event(
            OSEvent(
                event_type="calendar_sync",
                source="com.google.android.calendar",
                timestamp=daytime_ts,
                metadata={
                    "events": [
                        {
                            "event_id": "m1",
                            "title": "Project Demo Review",
                            "start_ts": daytime_ts + 1800,
                            "end_ts": daytime_ts + 5400,
                            "location": "Lab 204",
                        }
                    ]
                },
            ),
            now_ts=daytime_ts,
        )
        assert cal_res is None
        assert len(store.get_upcoming_calendar(now=daytime_ts)) == 1
        print("1_CALENDAR_SYNC_OK:", store.get_upcoming_calendar(now=daytime_ts)[0]["title"])

        # 2. WhatsApp dinner message correlates with calendar + enables RemoteInput fast-path
        ins_msg = await engine.process_event(
            OSEvent(
                event_type="notification",
                source="com.whatsapp",
                title="Mom",
                body="Free ho dinner ke liye?",
                timestamp=daytime_ts + 10,
                metadata={"notification_key": "0|com.whatsapp|99", "has_inline_reply": True},
            ),
            now_ts=daytime_ts + 10,
        )
        assert ins_msg is not None
        assert not ins_msg.suppressed
        assert "Project Demo Review" in ins_msg.spoken_brief
        assert ins_msg.suggested_action.action_type == "reply_notification"
        print("2_CORRELATION_OK:", ins_msg.spoken_brief, "| action:", ins_msg.suggested_action.action_type)

        # 3. Low battery while unplugged triggers L1_auto power saver
        ins_bat = await engine.process_event(
            OSEvent(
                event_type="battery",
                source="android.os.battery",
                timestamp=daytime_ts + 20,
                metadata={"level": 12, "charging": False},
            ),
            now_ts=daytime_ts + 20,
        )
        assert ins_bat is not None
        assert ins_bat.autonomy_level == "L1_auto"
        assert ins_bat.suggested_action.action_type == "enable_power_saver"
        print("3_LOW_BATTERY_OK:", ins_bat.autonomy_level, "|", ins_bat.spoken_brief)

        # 4. Scam KYC SMS with OTP/UPI triggers critical L3_gate + PII redaction
        ins_scam = await engine.process_event(
            OSEvent(
                event_type="sms",
                source="com.google.android.apps.messaging",
                title="Alert",
                body="Urgent KYC expired! Share OTP 482910 for user@okicici or account will be blocked.",
                timestamp=daytime_ts + 30,
            ),
            now_ts=daytime_ts + 30,
        )
        assert ins_scam is not None
        assert ins_scam.is_scam_warning and ins_scam.urgency == "critical" and ins_scam.autonomy_level == "L3_gate"
        assert "482910" not in ins_scam.spoken_brief and "user@okicici" not in ins_scam.spoken_brief
        stored_scam = store.get_recent_events(limit=1, event_type="sms")[0]
        assert "482910" not in stored_scam["body"] and "user@okicici" not in stored_scam["body"]
        print("4_SCAM_PII_OK:", ins_scam.urgency, ins_scam.autonomy_level, "|", ins_scam.spoken_brief)

        # 5. Active call suppresses non-critical notification
        await engine.process_event(
            OSEvent(event_type="call_state", source="telephony", timestamp=daytime_ts + 40, metadata={"state": "offhook"}),
            now_ts=daytime_ts + 40,
        )
        ins_call_sup = await engine.process_event(
            OSEvent(
                event_type="notification",
                source="org.telegram.messenger",
                title="Group",
                body="Check out this meme",
                timestamp=daytime_ts + 45,
            ),
            now_ts=daytime_ts + 45,
        )
        assert ins_call_sup is not None and ins_call_sup.suppressed and ins_call_sup.suppression_reason == "active_call"
        print("5_ACTIVE_CALL_SUPPRESS_OK:", ins_call_sup.suppression_reason)

        # 6. Quiet hours suppresses non-critical notification (clear call state first)
        await engine.process_event(
            OSEvent(event_type="call_state", source="telephony", timestamp=night_ts, metadata={"state": "idle"}),
            now_ts=night_ts,
        )
        ins_quiet = await engine.process_event(
            OSEvent(
                event_type="notification",
                source="com.instagram.android",
                title="Insta",
                body="Someone liked your photo",
                timestamp=night_ts + 5,
            ),
            now_ts=night_ts + 5,
        )
        assert ins_quiet is not None and ins_quiet.suppressed and ins_quiet.suppression_reason == "quiet_hours"
        print("6_QUIET_HOURS_OK:", ins_quiet.suppression_reason)

        store.close()

    # 7. FastAPI endpoint smoke test (POST /events, GET /insights, GET /context, PUT /preferences)
    from fastapi.testclient import TestClient
    import src.api.server as srv

    orig_use_llm = srv.insight_engine.use_llm
    srv.insight_engine.use_llm = False
    try:
        client = TestClient(srv.app)
        r_pref = client.put("/preferences", json={"preferences": {"language": "Hinglish", "quiet_hours": "off"}})
        assert r_pref.status_code == 200 and r_pref.json()["preferences"]["language"] == "Hinglish"

        r_evt = client.post(
            "/events",
            json={
                "event_type": "sms",
                "source": "com.google.android.apps.messaging",
                "title": "Bank",
                "body": "Auto-debit of Rs 199 scheduled tomorrow for UPI user@ybl",
                "timestamp": time.time(),
            },
        )
        assert r_evt.status_code == 200
        ins_data = r_evt.json()["insight"]
        assert ins_data is not None and ins_data["is_payment"] is True
        assert ins_data["autonomy_level"] == "L3_gate"
        assert "user@ybl" not in ins_data["spoken_brief"]

        ins_id = ins_data["insight_id"]
        assert client.get("/insights").status_code == 200
        assert client.post(f"/insights/{ins_id}/dismiss").json()["status"] == "dismissed"
        assert client.get("/context").status_code == 200
        print("7_API_ENDPOINTS_OK: payment_gate=L3_gate, redacted, dismissed")
    finally:
        srv.insight_engine.use_llm = orig_use_llm


if __name__ == "__main__":
    asyncio.run(main())
