# Phone OS for Voice — Architecture & Implementation Plan

An ambient, hands-free, cross-app Voice OS for Android powered by **Mobilerun (`mobilerun`, `mobilerun-portal`, `mobilerun-agents`)**, **Gemini Live API** (paid Cloud API), and **ADB (Wireless / USB)**.

---

## 1. Environment & Feasibility Notes

* **Python Version:** `mobilerun` and `mobilerun-agents` require **Python 3.11–3.13** (Python 3.14 is not supported). Use `uv venv --python 3.12` inside `mobilerun-agent/` so your global Python 3.14 stays untouched.
* **15-Step Limit:** `15` is only the default `max_steps` in Droidrun/Mobilerun.
  * Override via CLI (`--steps 30`), `AgentConfig(max_steps=30, reasoning=True)`, or `config.yaml`.
  * **Best practice:** Decompose multi-app voice commands into focused single-app sub-tasks and use **Android Deep Links** (`am start -a android.intent.action.VIEW -d ...`) so each sub-task completes in **3–8 steps**.

---

## 2. Recommended Voice Stack (Google / Gemini Only + Free Alternatives)

### Option A (Primary — Paid Gemini Live API, All-in-One)
Use **Gemini Live API** (`google-genai >= 3.0.0`, `v1beta`) with `gemini-live-1`, `gemini-live-duplex-1`, or `gemini-2.5-flash-native-audio-latest` (verified available on your key). It replaces separate STT + LLM + TTS hops with one bidirectional WebSocket stream:
* **Audio I/O:** 16 kHz 16-bit PCM mono input (mic/earbuds) → 24 kHz 16-bit PCM output (speaker/earbuds).
* **Built-in VAD & Barge-In:** Automatically detects user speech mid-response and emits `server_content.interrupted = True` so you can immediately flush the speaker playback queue.
* **Multilingual & Dialect Code-Switching:** Natively understands Hindi/Hinglish/regional dialects and replies in the user's spoken language.
* **Mid-Stream Tool Calling:** Invokes tools (`dispatch_mobile_task`, `confirm_action`, `read_notifications`) while maintaining conversational state.

### Option B (Google / Gemini Separate STT & TTS)
If you want decoupled STT and TTS using **only Gemini/Google models** (verified on your key):
* **STT:** `gemini-transcribe-live-1` (streaming live transcription) or audio input to `gemini-2.5-flash`.
* **TTS:** `gemini-2.5-flash-preview-tts` / `gemini-3.8-flash-tts` (supports Hindi, English, and natural conversational tone).

### Option C (100% Free / Zero-Cost Alternatives)
To save Gemini audio credits or run offline on-device:
* **Android Built-in Google STT & TTS (Free, On-Device):**
  * **STT:** Android `SpeechRecognizer` (Google Speech Services — free, supports Hindi, Indian English, and regional dialects).
  * **TTS:** Android `TextToSpeech` (Google TTS engine built into Android — free, offline-capable).
* **Local / Open-Source (Laptop or Termux):**
  * **STT:** `faster-whisper` (free, runs locally).
  * **TTS:** `Kokoro-82M` (free, local) or `edge-tts` (free).

---

## 3. System Architecture

Combines **Screenless Pocket OS**, **Risk-Gated Guardrails**, and **Multilingual Code-Switching**:

```text
  [Earbuds / Mic & Speaker]
             │  16kHz PCM in / 24kHz PCM out (PyAudio / sounddevice)
             ▼
┌─────────────────────────────────────────────────────────────────┐
│ 1. VOICE & DIALOGUE LAYER (Gemini Live API - Bidirectional WS)  │
│    • Always-on VAD + Barge-in interruption handling             │
│    • Multilingual code-switching (Hinglish / English)           │
│    • Proactive Triage: summarizes incoming notifications        │
└──────────────┬──────────────────────────────────▲───────────────┘
               │ Tool Calls                       │ Status / Results
               ▼                                  │
┌─────────────────────────────────────────────────────────────────┐
│ 2. BRAIN & GUARDRAIL ROUTER (Python Asyncio Orchestrator)       │
│    • Decomposes 1 breath → ordered/parallel sub-tasks           │
│    • Risk Classifier:                                           │
│       - LOW RISK (read, mute, timer, check ETA) → Auto-execute  │
│       - HIGH RISK (send msg, book ride, pay) → Pause & Confirm  │
│    • Deep-Link Accelerator (jumps straight to WhatsApp/Maps/etc)│
└──────────────┬──────────────────────────────────▲───────────────┘
               │                                  │
      ┌────────┴────────┐                ┌────────┴────────┐
      ▼                 ▼                │                 │
┌───────────┐   ┌───────────────┐   ┌────┴─────────────────┴────┐
│ 3. HANDS  │   │  DEEP LINKS   │   │ 4. CONTEXT STREAM         │
│ mobilerun │   │  via ADB      │   │ mobilerun-portal          │
│  -agents  │   │  am start ... │   │ • WS :8081 (Notifs/SMS)   │
│ (Gemini   │   │  (Skip 5 taps)│   │ • HTTP :8080 (UI Tree/    │
│  2.5Flash)│   └───────┬───────┘   │   Screenshots/Actions)    │
└─────┬─────┘           │           └─────────────▲─────────────┘
      │                 │                         │
      └─────────────────▼─────────────────────────┘
             [ Android Device via Wireless ADB ]
```

### Core Flows
1. **Proactive Screenless Triage:** `mobilerun-portal` pushes notifications and SMS over WebSocket (`ws://localhost:8081`). The triage module batches them and triggers Gemini Live to whisper a 1-sentence brief (e.g., *"Rohan asked if you've left—want me to reply with your Maps ETA?"*).
2. **One-Breath Multi-App Macros:** A single sentence is split into sub-tasks sharing context (e.g., ETA from Maps is injected into the WhatsApp reply).
3. **Interruptible Guardrails:**
   * **LOW RISK** (check ETA, mute chat, read notification, set timer) → executes immediately.
   * **HIGH RISK** (send message, confirm ride, place order, pay) → stages the action on screen, pauses before the final tap, reads the summary aloud, and waits for `"confirm"` or a live mid-sentence modification (`interrupted=True`).

### 3A. Phone-Only Standalone Target Architecture (Zero Laptop)
While the laptop + ADB setup above is used for rapid development and stage demos, the **final standalone product runs 100% on the Android phone** with no laptop or ADB:

```text
┌─────────────────────────── ANDROID PHONE ───────────────────────────┐
│  [Bluetooth Earbuds / Mic & Speaker]                                │
│         │  16kHz PCM in / 24kHz PCM out                             │
│         ▼                                                           │
│  [Foreground Voice Service] ◄──► Gemini Live API (WSS over 4G/Wi-Fi)│
│         │  Tool Calls / Confirmations                               │
│         ▼                                                           │
│  [On-Device Orchestrator & Guardrails]                              │
│         ├──► Android Intent Deep Links (startActivity)              │
│         └──► AccessibilityService + NotificationListenerService     │
│              (Read UI tree, tap/swipe/type, stream notifs & SMS)    │
└─────────────────────────────────────────────────────────────────────┘
```

Two paths to ship on-device:
1. **Native Android App (Kotlin APK — Recommended End Product):**
   Extend `mobilerun-portal` (or pair a Kotlin companion app) with an Android Foreground Service using `AudioRecord`/`AudioTrack`, an OkHttp WebSocket client to Gemini Live API (`v1beta`), `NotificationListenerService`, and `AccessibilityService` + `startActivity(Intent)`. Install once—works locked in your pocket.
2. **On-Device Python (Termux + Local Portal — Fastest Prototype):**
   Run the Python `mobilerun-agent` directly inside **Termux** on the phone, communicating with `mobilerun-portal` locally at `http://127.0.0.1:8080` and `ws://127.0.0.1:8081` (no ADB or laptop required).

### 3B. Dynamic Dialect-to-Action Compiler (Zero App-Name Prompting)
Users should speak naturally in any **local dialect / code-switched language** (Hindi, Hinglish, Bhojpuri, Tamil, etc.) **without naming apps or UI steps** (e.g., *"Bhai ghar jaane ke liye gaadi book kar de aur mummy ko bol de 20 min me aa raha hu"*).

To make execution fast and dynamic in the fewest steps possible:
1. **Installed App Registry (`app_registry.py`):** On startup, the agent caches the user's installed packages and preferred category defaults (e.g., `ride → Uber/Ola`, `messaging → WhatsApp`, `food → Zomato/Swiggy`, `music → Spotify/YT Music`).
2. **Intent Compiler (`intent_compiler.py`):** Gemini translates the raw dialect utterance into a structured, minimal execution plan:
   * Infers the right app(s) from the App Registry.
   * Attaches a **Deep Link / Android Intent** whenever available (`wa.me`, `geo:`, `uber://`, `spotify:`) to skip home-screen scrolling and 4–5 menu taps.
   * Rewrites the goal into a **crisp, English UI-grounded instruction** for `mobilerun-agents` (cutting 12-step exploration down to **2–4 steps**).
   * Replies back to the user in their **same spoken language/dialect**.
3. **Voice Response Summarizer (Never Read Raw Logs or Screens):**
   * Raw UI trees, step logs (`tap_element`, `swipe`), timestamps, and long notification dumps stay **strictly in the background logs**—never spoken aloud.
   * Before speaking, Gemini compresses the final outcome or notification thread into a **natural 1-sentence human summary** in the user's dialect (e.g., *"Cab 4 min me aa rahi hai aur mummy ko message bhej diya"* instead of reading app UI text verbatim).

---

## 4. Target Repository Structure (`mobilerun-agent/`)

```text
mobilerun-agent/
├── pyproject.toml              # uv project (Python 3.12)
├── config.yaml                 # Mobilerun AgentConfig (max_steps: 25, reasoning: true)
├── .env.example                # GEMINI_API_KEY, PORTAL_AUTH_TOKEN, ADB_DEVICE
├── ARCHITECTURE_AND_PLAN.md    # This document
├── src/
│   ├── main.py                 # Entrypoint: Portal WS listener + Gemini Live voice loop
│   ├── voice/
│   │   ├── audio_io.py         # Mic capture (16kHz) & speaker queue (24kHz) with flush()
│   │   └── live_session.py     # Gemini Live API bidirectional WS + tool calls + barge-in
│   ├── brain/
│   │   ├── app_registry.py     # Discovers installed apps & maps categories (ride, chat, food)
│   │   ├── intent_compiler.py  # Dialect → minimal English UI sub-tasks + deep links
│   │   ├── orchestrator.py     # Multi-app task decomposition & shared context
│   │   ├── guardrails.py       # LOW vs HIGH risk state machine
│   │   └── triage.py           # Notification filtering & 1-sentence brief generator
│   ├── mobile/
│   │   ├── agent_runner.py     # mobilerun-agents wrapper (custom max_steps)
│   │   ├── deep_links.py       # ADB intent launchers (WhatsApp, Maps, Spotify, Uber, etc.)
│   │   └── portal_ws.py        # mobilerun-portal WS (:8081) & HTTP (:8080) client
│   └── ui/
│       └── dashboard.py        # Live transcript + risk tag + action log for demo
└── scripts/
    ├── setup_device.ps1        # Wireless ADB check + port forwarding (8080, 8081)
    └── dry_run.py              # Single-command smoke test without voice
```

---

## 5. Wireless ADB Debugging Setup (Same Wi-Fi Network)

Since your laptop and Android phone are on the same Wi-Fi network, you can connect completely wirelessly (Android 11+):

1. **On your Android Phone:**
   * Go to **Settings → About Phone** and tap **Build Number** 7 times to enable **Developer Options**.
   * Go to **Settings → System → Developer Options**.
   * Enable **Wireless debugging** (and **USB debugging** as backup).
   * Tap **Wireless debugging → Pair device with pairing code**.
   * Note the **IP address & pairing port** (e.g., `192.168.1.45:37123`) and the **6-digit pairing code**.

2. **On your Laptop (PowerShell):**
   ```powershell
   # Step 1: Pair once using the pairing port and code shown on the phone
   adb pair 192.168.1.45:37123
   # Enter the 6-digit pairing code when prompted

   # Step 2: Connect using the main IP:Port shown on the Wireless debugging screen (different from pairing port!)
   adb connect 192.168.1.45:41234

   # Step 3: Verify connection
   adb devices -l
   ```

3. **Install & Configure `mobilerun-portal` on the Phone:**
   * Install the `mobilerun-portal` APK (`adb install mobilerun-portal.apk` or install directly on phone).
   * Open **Mobilerun Portal** on the phone and grant:
     * **Accessibility Service** permission
     * **Notification Access** permission
     * **SMS / Overlay** permissions (if prompted)
   * Enable the **Local HTTP (`8080`)** and **WebSocket (`8081`)** server in Portal settings and note the auth token.
   * Forward the ports over your wireless ADB connection:
     ```powershell
     adb forward tcp:8080 tcp:8080
     adb forward tcp:8081 tcp:8081
     ```

*(Tip: Once connected via Wireless ADB, `scrcpy` also works wirelessly for your hackathon projector demo!)*

---

## 6. Step-by-Step Build & Dry-Run Checklist

- [ ] **Phase 1 — Device & Portal:** Connect phone via Wireless ADB, install `mobilerun-portal`, grant Accessibility + Notification access, forward ports `8080` and `8081`.
- [ ] **Phase 2 — Python 3.12 Environment:** Initialize `uv` project in `mobilerun-agent/` with Python 3.12, install `mobilerun`, `mobilerun-agents`, `google-genai`, `sounddevice`, `numpy`, `websockets`, `python-dotenv`.
- [ ] **Phase 3 — Dry Run:** Run `dry_run.py` to verify Portal WebSocket events + a single `mobilerun-agents` command with Gemini Flash.
- [ ] **Phase 4 — Voice Loop:** Implement `audio_io.py` + `live_session.py` and test hands-free mic/earbud conversation with barge-in.
- [ ] **Phase 5 — Brain & Guardrails:** Wire up `orchestrator.py`, `deep_links.py`, `guardrails.py`, and `triage.py`.
- [ ] **Phase 6 — Demo Polish:** Pair `scrcpy` wireless mirror with the live action/transcript dashboard.
