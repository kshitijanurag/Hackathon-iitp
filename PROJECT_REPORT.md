# Phone OS for Voice — Complete Project Report

> **A next-generation AI Accessibility Layer for Android that empowers less tech-savvy, elderly, and specially-abled users to control every app seamlessly through natural voice in their own language—with built-in PII redaction, deterministic payment guardrails, and a Zero-ADB upgrade path.**

---

## 1. Problem Statement

Today's smartphones are designed for sighted, fluent-English, tech-savvy users who can navigate nested menus and tiny touch targets. That leaves **millions of less tech-savvy users (elderly parents, first-time smartphone users, non-English-first speakers) and specially-abled people (visually impaired or motor-impaired users)** locked out of everyday digital tasks:

* **Accessibility Gap (TalkBack & Voice Access Fall Short):** Built-in accessibility tools force users to memorize exact button labels or step through screens one tedious tap at a time. They fail on complex multi-app goals like *"Reply to Rohan on WhatsApp with my Maps ETA"* or *"Find the best earphone under budget on Amazon."*
* **Language & Digital Literacy Barrier:** Users think and speak in **Hindi, Hinglish, Marathi, Tamil, Bhojpuri**, or regional dialects without knowing app names or English UI terms—yet most apps are strictly in English.
* **Third-Party App Silos:** Standard assistants (Siri, Google Assistant) stop working the moment an action lives inside a third-party app without custom integrations.
* **Safety, Scam & Privacy Risk:** Elderly and less tech-savvy users are the most vulnerable to accidental payments, confusing checkout pages, or leaking OTPs/UPI IDs/card numbers aloud or to cloud prompts.
* **Cognitive Overload:** Reading raw screen elements, step logs, or 14 unread notifications verbatim overwhelms users instead of giving one calm, clear spoken sentence.

---

## 2. Solution — "Phone OS for Voice"

A single always-on voice interface that acts as an **autonomous, privacy-first operating layer** over *every* installed Android app:
1. **Zero App-Name Prompting:** Automatically discovers installed apps on the user's phone (`AppRegistry`) and maps natural human intents to the right app without the user naming it.
2. **Any-Language Dialect Understanding & Matching Replies:** Compiles commands in Hindi, Hinglish, Marathi, regional dialects, or English into crisp English UI instructions—and **replies strictly in the user's spoken language/dialect**.
3. **1-Sentence Voice Summaries (Never Read Raw Logs):** Strips step logs (`tap_element`, `swipe`), UI trees, and noisy notification dumps; speaks only a natural 1-sentence human result.
4. **Intelligent Dynamic Skills (`SkillRegistry`):** Dynamically decides when to trigger `compare_products` (only when asked to compare prices/options across apps), `multi_app_chain` (injecting live data from Step 1 into Step 2 via `{PREVIOUS_RESULT}`), `smart_comms`, `ride_and_commute`, or `device_and_media`.
5. **Security & Trust First:**
   * **`PIIGuard`:** Redacts OTPs/PINs, card numbers, UPI IDs, Aadhaar, PAN, emails, phone numbers, and Bearer/API tokens before logging, broadcasting, sending to LLMs, or speaking aloud.
   * **Deterministic Payment & High-Risk Guardrails:** Never trusts the LLM's `risk_level` alone—forces `HIGH RISK` confirmation (with a **60s TTL**) on payment apps (`GPay`, `PhonePe`, `Paytm`), `upi://` links, and high-impact verbs (`pay`, `transfer`, `send`, `order`, `delete`).
   * **Screen & Password Masking (`--mask` + `FLAG_SECURE`):** Replaces password/vault fields with `***`, blacks out sensitive screenshot regions, and safely pauses on protected banking/UPI PIN screens so the user completes the final biometric/PIN tap manually.
6. **Dynamic Step Continuation & Checkpoint Cache:** Tasks aren't stuck on a fixed 15-step ceiling—if a run hits its step budget, completed steps are cached (`.task_cache.json`, 10-min TTL) and resumed automatically on the current screen.

---

## 3. System Architecture

### A. Current Working Dev/Hybrid Architecture (ADB + Mobilerun Portal)
```text
  [Earbuds / Mic & Speaker]
             │  16kHz PCM in / 24kHz PCM out (sounddevice)
             ▼
┌─────────────────────────────────────────────────────────────────┐
│ 1. VOICE & API LAYER                                            │
│    • Gemini Live API (bidirectional WS, VAD + barge-in flush)   │
│    • FastAPI + WS Server (/health, /command, /confirm, /cancel) │
└──────────────┬──────────────────────────────────▲───────────────┘
               │                                  │
               ▼                                  │
┌─────────────────────────────────────────────────────────────────┐
│ 2. BRAIN, SKILLS & SECURITY LAYER                               │
│    • AppRegistry (auto-discovers installed apps)                │
│    • SkillRegistry + IntentCompiler (dialect → minimal plan)    │
│    • PIIGuard (OTP/card/UPI/Aadhaar/PAN/phone redaction)        │
│    • GuardrailManager (deterministic risk override + 60s TTL)   │
│    • VoiceOSOrchestrator (asyncio.Lock + {PREVIOUS_RESULT})     │
└──────────────┬──────────────────────────────────▲───────────────┘
               │                                  │
      ┌────────┴────────┐                         │
      ▼                 ▼                         │
┌───────────┐   ┌───────────────┐   ┌─────────────┴─────────────┐
│ 3. HANDS  │   │  DEEP LINKS   │   │ 4. CONTEXT & CONTINUATION │
│ mobilerun │   │  (0.2s jumps) │   │ • TaskCheckpointCache     │
│  -agents  │   │  Amazon/Maps/ │   │ • mobilerun-portal WS     │
│  (--mask) │   │  Flipkart/WA  │   │ • NotificationTriage      │
└─────┬─────┘   └───────┬───────┘   └───────────────────────────┘
      └─────────────────▼──────────────────────────┘
                [ Android Device via ADB ]
```

### B. Target Shipped Architecture (Zero-ADB `/ws/device` — Already Implemented on Backend)
Once the Kotlin Android app connects outbound to `ws://<PC_IP>:8000/ws/device`, the backend automatically switches `execution_mode` from `adb_fallback` → **`remote_ws`**:
* Phone's `AccessibilityService` + `NotificationListenerService` sends UI trees, API 30+ screenshots, installed packages (`device_hello`), and notifications over WebSocket.
* PC backend runs `RemoteDeviceOperator` (Gemini Vision + UI-tree loop with `is_password` masking & `FLAG_SECURE` handoff) and sends atomic commands (`tap`, `swipe`, `input_text`, `launch_app`, `open_uri`, `global_action`, `request_user_input`) back over WebSocket.
* **No USB cable, no Developer Options, no Wireless Debugging, no ADB.**

---

## 4. Work Done Till Now (Verified Results)

All components live in `mobilerun-agent/` and have been verified end-to-end on a physical **Samsung Galaxy A23 5G (`SM_A236E`, Android 14)** and automated tests:

| Area | Status | Observed Verification |
| :--- | :--- | :--- |
| **Environment & Portal** | Done | Python 3.12 `.venv` (`uv`), `mobilerun 1.0.0`, `mobilerun-agents 0.1.0`, `com.mobilerun.portal v1.1.2` active & verified (`Portal is accessible.`) |
| **App Discovery (`app_registry.py`)** | Done | Auto-discovered 8 categories on phone: WhatsApp, Ola, Zomato, Amazon, Blinkit, YouTube, Google Maps, Paytm, Chrome |
| **Multilingual Compiler (`intent_compiler.py`)** | Done | Hinglish (`"Bhai battery kitni hai..."`) & Marathi (`"माझ्या फोनची बॅटरी..."` → `"तुमच्या फोनची बॅटरी १००% आहे."`) verified |
| **Dynamic Skills (`skills.py`)** | Done | `compare_products` splits Swiggy + Zomato compare into 2 low-risk subtasks; direct orders skip comparison and trigger `high` risk |
| **Speed Optimization** | Done | Search deep links (`https://www.amazon.in/s?k=...` in `0.2s`) + `settle_delay: 0.3` dropped Amazon task time from **`122s` → `49.1s`** (2.5× faster) |
| **Live Autonomous Demo (`scripts/demo.py`)** | Done | 3-part demo passed live in **60s**: Hinglish multi-screen check (`100%` + Wi-Fi), PhonePe `₹500` payment pause & cancel, and `PIIGuard` redaction |
| **Real `FLAG_SECURE` Boundary** | Done | Live Amazon checkout test navigated autonomously with step-cache continuation (`5 cached steps`) and stopped safely at the protected screen without paying |
| **Security & PII Layer (`pii_guard.py`, `guardrails.py`, `vault.py`)** | Done | Automated tests verified `PIIGuard.redact()`, deterministic `high`-risk override on payments even if LLM tags `low`, `--mask` + `--no-record`, `60s` TTL, and `API_AUTH_TOKEN` (`401` without token, `200` with token) |
| **Zero-ADB Backend (`remote_operator.py`, `server.py`)** | Done | Mock WebSocket phone tests verified `WS /ws/device`, `device_hello`, `ping`/`pong`, `execution_mode: "remote_ws"`, password masking, and `FLAG_SECURE` pause + checkpoint |
| **Voice Loop (`audio_io.py`, `live_session.py`)** | Built & Tested | Connected to `gemini-live-1`, auto-selected Bluetooth headset mic (`Rockerz 512 ANC`), transcribed `"Turn on the power saving mode."`, non-blocking tool execution + auto-reconnect |

---

## 5. Key Engineering Challenges Solved

1. **Windows Username With Spaces (`async_adbutils`):** Patched `async_adbutils/_utils.py` (`create_subprocess_exec(*command)` instead of unquoted `create_subprocess_shell(" ".join(command))`).
2. **Muted Laptop Mic vs. Bluetooth Headset:** Added `_auto_pick_input_device()` + RMS calibration in `audio_io.py` (laptop mic read `RMS=0.48`, Bluetooth headset read `RMS=95.60`).
3. **Gemini Live Keepalive Timeout (`1011`):** Moved tool execution out of `_receive_loop` into `asyncio.create_task(...)` and added auto-reconnect so long mobile tasks never freeze the audio WebSocket.
4. **Transient API `503` Spikes & Deprecated Models:** Added automatic fallback chain (`gemini-2.5-flash` → `gemini-3.5-flash-lite` → `gemini-3-flash-preview`).
5. **Android `/system/bin/sh` Deep-Link Splitting:** Wrapped `uri` with `shlex.quote(uri)` in `deep_links.py` so `;` and `&` in URIs never break `am start`.
6. **False Step-Continuation Loops:** Tightened `_should_continue()` so `(0 steps)`, `ValueError`, and `blocked:` fail cleanly instead of retrying 3×.
7. **Amazon WebView Vision Requirement:** Kept `vision: on` for accuracy on WebView product cards while keeping `settle_delay: 0.3` and `0.2s` search deep links for speed.

---

## 6. Repository Structure

```text
Hackathon-iitp/
├── .gitignore                          # Excludes .env, .venv/, *.apk, .task_cache.json
├── PROJECT_REPORT.md                   # This document
└── mobilerun-agent/
    ├── pyproject.toml                  # Python 3.11–3.13 dependencies (uv)
    ├── config.yaml                     # Mobilerun agent profile (gemini-2.5-flash, vision: on, settle_delay: 0.3)
    ├── .env.example                    # Environment variable template
    ├── README.md                       # Setup, ADB, Portal APK & run instructions
    ├── ARCHITECTURE_AND_PLAN.md        # System design & voice stack rationale
    ├── KOTLIN_APP_GUIDE.md             # Companion Jetpack Compose app guide & API contract
    ├── ZERO_ADB_PROTOCOL.md            # Exact JSON WebSocket spec for WS /ws/device
    ├── scripts/
    │   └── demo.py                     # 3-part autonomous hackathon demo
    └── src/
        ├── main.py                     # Entrypoint (--mode api | voice | cli)
        ├── api/server.py               # FastAPI + /ws/events + Zero-ADB /ws/device
        ├── voice/
        │   ├── audio_io.py             # 16kHz/24kHz PCM, RMS VAD, Bluetooth mic auto-pick, barge-in flush
        │   └── live_session.py         # Gemini Live bidirectional WS + non-blocking tool calling
        ├── brain/
        │   ├── app_registry.py         # Installed app discovery (ADB & Zero-ADB)
        │   ├── skills.py               # Dynamic SkillRegistry (compare_products, multi_app_chain, etc.)
        │   ├── intent_compiler.py      # Any-language dialect → skill-routed English UI plan + voice summary
        │   ├── pii_guard.py            # OTP/card/UPI/Aadhaar/PAN/phone/token redaction
        │   ├── guardrails.py           # Deterministic payment/high-risk override + 60s TTL
        │   ├── triage.py               # Notification deduplication + PII-safe briefs
        │   ├── vault.py                # Encrypted credential key listing (never exposes secrets)
        │   └── orchestrator.py         # Device lock, context chaining, remote_ws/adb_fallback routing
        └── mobile/
            ├── deep_links.py           # Safe ADB intent/deep-link launcher
            ├── agent_runner.py         # mobilerun-agents runner (--mask, --no-record, step continuation)
            ├── task_cache.py           # Persistent JSON checkpoint cache
            ├── portal_ws.py            # Mobilerun Portal WebSocket notification client
            └── remote_operator.py      # Zero-ADB Gemini Vision + UI-tree operator over /ws/device
```

---

## 7. Future Scope & Shipping Roadmap

### Phase 1 — Companion Kotlin App (Zero-ADB MVP)
* Implement the 4 Jetpack Compose screens from [KOTLIN_APP_GUIDE.md](mobilerun-agent/KOTLIN_APP_GUIDE.md) (Voice Orb Home, 60s Payment Confirmation Sheet, Notification Feed, Security & Vault Settings).
* Connect the app's `AccessibilityService` + `NotificationListenerService` to `WS /ws/device` per [ZERO_ADB_PROTOCOL.md](mobilerun-agent/ZERO_ADB_PROTOCOL.md).
* Use Android's built-in `SpeechRecognizer` + `TextToSpeech` as a **100% free on-device voice I/O** option alongside Gemini Live.

### Phase 2 — Persistent Memory, Telemetry & Speed (`<5s` Repeated Tasks)
* **SQLite Store (`memory_store.py`):** Replace `.task_cache.json` with zero-dependency SQLite storing:
  1. **User Preference Memory:** Saved aliases (*"ghar"* → Home address, *"mummy"* → contact, default ride/food app, preferred language).
  2. **Redacted Telemetry & Security Audit Log:** Latency, step counts, success rate per app, and every `high`-risk/payment confirmation decision (with PII scrubbed).
  3. **Macro & Deep-Link Cache:** Replay verified frequent workflows in **2–3 seconds with 0 LLM calls**.

### Phase 3 — True Standalone On-Device APK (Zero Laptop)
* Move `IntentCompiler`, `PIIGuard`, `GuardrailManager`, and Gemini Live WSS client directly inside the Kotlin APK inside a background `ForegroundService` with `REQUEST_IGNORE_BATTERY_OPTIMIZATIONS`.
* Phone runs locked in the user's pocket connected solely to Bluetooth earbuds and 4G/Wi-Fi.

### Phase 4 — Next-Gen Capabilities & Cloud Scale
* **Live Call Sidekick:** Listen during speakerphone calls to silently stage WhatsApp drafts, calendar invites, or bill lookups for one-tap post-call confirmation.
* **Proactive Conversation Triage:** Read full chat context before whispering a single 1-sentence brief (*"Mom asked about dinner at 8; your calendar is busy until 8:30—reply 9 PM?"*).
* **Multi-User Cloud Scale:** Migrate SQLite → **Postgres** and in-memory/local task cache → **Redis** only when scaling to multiple cloud FastAPI workers and thousands of concurrent devices.
