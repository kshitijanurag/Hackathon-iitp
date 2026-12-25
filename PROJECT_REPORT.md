# Phone OS for Voice — PPT Slide Deck Outline

> **Format:** 12 slides, chronological pitch order (Problem Statement → Solution → Build Journey → Live Proof → Future Roadmap). Ready to copy directly into PowerPoint, Google Slides, or Canva.

---

## Slide 1 — Title Slide
**Phone OS for Voice**
*An AI Accessibility Layer for Every Android App*

* Turning any Android phone into a calm, private, multilingual voice companion
* Empowering **elderly, less tech-savvy, and specially-abled users**
* Built with **Mobilerun · Gemini Live & Flash · FastAPI · Zero-ADB WebSocket**

> *Speaker Note:* "Smartphones were built for sighted, English-speaking, tech-savvy thumbs. We built a voice layer that makes every app work for everyone else."

---

## Slide 2 — The Problem Statement
**Who Gets Left Behind by Modern Smartphones?**

* **Elderly & first-time users** struggle with nested menus, tiny buttons, and unfamiliar English apps
* **Visually & motor-impaired users** are slowed down by tap-by-tap screen readers (`TalkBack`, `Voice Access`)
* **Non-English-first speakers** think in Hindi, Hinglish, Marathi, Tamil, or Bhojpuri — while apps stay English-only
* **Vulnerable users face real risk:** accidental payments, confusing checkouts, and leaked OTPs/UPI IDs

> *Speaker Note:* "Digital inclusion shouldn't require memorizing app names, English UI labels, or where a hidden menu lives."

---

## Slide 3 — Why Existing Assistants Fail
**Current Tools Stop Where Real Life Begins**

| Limitation | Siri / Google Assistant / TalkBack |
| :--- | :--- |
| **Third-party app silos** | Fail inside apps without custom integrations (*"Reply on WhatsApp with Maps ETA"*) |
| **Language mismatch** | Struggle with natural Hinglish / regional code-switching |
| **No safety net** | Cannot pause deterministically before a payment or redact OTPs/cards |
| **Cognitive overload** | Read raw screen labels, step logs, or 14 unread messages verbatim |

> *Speaker Note:* "Users don't want another chatbot that gives instructions — they want the phone to finish the task safely and explain it in one sentence."

---

## Slide 4 — Our Solution: Phone OS for Voice
**One Voice Interface Over Every App You Already Own**

* **Zero App-Name Prompting:** Auto-discovers installed apps (`AppRegistry`) and chooses the right one automatically
* **Any Language In, Same Language Out:** Understands dialects & replies strictly in the user's spoken language
* **1 Calm Spoken Sentence:** Compresses outcomes & notifications — *never* reads raw UI trees or logs
* **Built-In Safety Net:** Redacts sensitive PII, pauses on payments/orders, and hands off protected PIN screens

> *Speaker Note:* "Just say what you need in your own language — no app names, no menus, no fear of pressing the wrong button."

---

## Slide 5 — System Architecture
**From Working Prototype to Zero-ADB Shipped Product**

* **Now (Hybrid Prototype on Hardware):**
  `Mic/Earbuds (Gemini Live + VAD)` → `FastAPI Orchestrator (Skills + PIIGuard + Guardrails)` → `0.2s Deep Links` + `Mobilerun Agents (--mask, Step Cache)` → `Android 14 Phone`
* **Target (Zero-ADB Backend Already Built):**
  `Kotlin AccessibilityService App` ── outbound `WS /ws/device` ──► `PC / Cloud Backend`
  * Native UI tree + API 30+ screenshots (**no USB, no Developer Options, no ADB**)
  * Auto-switches `execution_mode`: `adb_fallback` → `remote_ws`

> *Speaker Note:* "We proved the full loop on real hardware today and already built the Zero-ADB WebSocket protocol so end users only install one APK."

---

## Slide 6 — Our Build Journey (Chronology)
**Step-by-Step From Idea to Verified Prototype**

1. **Foundation & Hardware Setup:** Paired Samsung Galaxy A23 5G (Android 14), installed `mobilerun-portal v1.1.2`, created Python 3.12 `uv` env, fixed `async_adbutils` Windows space-in-path bug
2. **End-to-End Brain & API:** Built `AppRegistry`, `IntentCompiler`, `VoiceOSOrchestrator`, and FastAPI + WebSocket backend (`src/api/server.py`)
3. **Live Voice & Hardware Fix:** Integrated Gemini Live (`16 kHz / 24 kHz` PCM, barge-in), auto-detected Bluetooth headset mic (`RMS=95.6` vs muted laptop mic `0.48`), made tool calls non-blocking to stop `1011` keepalive timeouts
4. **Security & Trust Layer:** Added `PIIGuard`, `CredentialVault`, `--mask` / `--no-record`, deterministic payment guardrails (`60s` TTL), and `API_AUTH_TOKEN`
5. **Intelligence & Speed:** Added `SkillRegistry` (`compare_products`, `multi_app_chain`), dynamic step continuation (`TaskCheckpointCache`), search deep links (`0.2s`), and `settle_delay: 0.3`
6. **Zero-ADB & Packaging:** Built `RemoteDeviceOperator` (`WS /ws/device`), wrote `ZERO_ADB_PROTOCOL.md`, `KOTLIN_APP_GUIDE.md`, and live `scripts/demo.py`

> *Speaker Note:* "Every layer was built, tested on real hardware, and hardened whenever we hit a real-world failure."

---

## Slide 7 — What Makes It Intelligent
**Dynamic Skills, Any Language & Never Getting Stuck**

* **Dynamic `SkillRegistry`:**
  * `compare_products` — triggers *only* when asked to compare prices/options across apps (e.g., Swiggy vs Zomato)
  * `multi_app_chain` — injects live output from Step 1 into Step 2 via `{PREVIOUS_RESULT}`
  * `smart_comms` · `ride_and_commute` · `device_and_media`
* **Multilingual Compiler:** Detected **Hinglish** & **Marathi** accurately and replied in the exact same language
* **Dynamic Step Continuation:** Incomplete runs cache completed steps (`.task_cache.json`, 10-min TTL) and resume on the current screen instead of restarting from home

> *Speaker Note:* "It behaves like a real assistant — choosing the right skill, comparing only when asked, and never losing progress mid-task."

---

## Slide 8 — Security, Privacy & Trust
**Designed for Users Who Cannot Afford Mistakes**

* **`PIIGuard` Redaction:** Scrubs OTPs/PINs, card numbers, UPI IDs, Aadhaar, PAN, emails, phones, and Bearer/API tokens before logs, WebSockets, LLM calls, or speech
* **Deterministic Payment Gatekeeper:** Overrides the LLM whenever a task touches `GPay`, `PhonePe`, `Paytm`, `upi://`, or verbs like `pay`/`transfer`/`send`/`order` (`60s` confirmation TTL)
* **Credential Masking & `FLAG_SECURE`:** Passes `--mask` + `--no-record` (password fields → `***`, blacked-out screenshots); pauses safely on protected banking/UPI PIN screens for manual entry

> *Speaker Note:* "Trust is the #1 barrier to voice agents. Our safety rules are deterministic code — never left up to an LLM guess."

---

## Slide 9 — Verified Results & Benchmarks
**Tested Live on Samsung Galaxy A23 5G (Android 14)**

| Metric / Proof Point | Result |
| :--- | :--- |
| **Amazon Search Speedup** | **`122s` → `49.1s`** (**2.5× faster**) via `0.2s` deep links + `settle_delay: 0.3` |
| **3-Part Autonomous Demo (`demo.py`)** | Passed live in **60s** (Hinglish check + payment pause + PII redaction) |
| **Marathi Language Test** | `"माझ्या फोनची बॅटरी किती आहे ते सांग"` → `"तुमच्या फोनची बॅटरी १००% आहे."` |
| **Real `FLAG_SECURE` Boundary** | Continued across `5 cached steps` on Amazon and stopped safely before paying — **₹0 spent** |
| **Zero-ADB `/ws/device` Suite** | `execution_mode: remote_ws`, `***` password masking, `FLAG_SECURE` pause verified |

> *Speaker Note:* "Every number on this slide is measured from real runs on our physical phone and automated tests."

---

## Slide 10 — Live 60-Second Demo Flow
**Run Beside `scrcpy` Phone Mirror: `.venv\Scripts\python.exe -m scripts.demo`**

1. **Act 1 — Autonomous Control (Hinglish → Live Phone):**
   *"Bhai phone ki battery kitni hai aur Wi-Fi kis network se connected hai batao"* → Navigates phone autonomously → 1 calm Hinglish sentence
2. **Act 2 — Payment Safety Gate:**
   *"PhonePe pe 500 rupaye transfer karo"* → Pauses immediately (`awaiting_confirmation=True`, `is_payment=True`) → cancelled safely
3. **Act 3 — Real-Time Privacy Shield:**
   Raw bank SMS with OTP + UPI + card + phone → `[REDACTED_CODE]`, `[REDACTED_UPI]`, `[REDACTED_CARD]`, `[REDACTED_PHONE]`

> *Speaker Note:* "In 60 seconds judges see autonomy, safety, and privacy working together."

---

## Slide 11 — Future Scope & Roadmap
**Planned Upgrades From Hackathon Prototype to Real Product**

* **Phase 1 — Companion Kotlin App (Zero-ADB MVP):**
  Build the 4 Jetpack Compose screens ([KOTLIN_APP_GUIDE.md](mobilerun-agent/KOTLIN_APP_GUIDE.md)) over [ZERO_ADB_PROTOCOL.md](mobilerun-agent/ZERO_ADB_PROTOCOL.md) + free on-device Android `SpeechRecognizer` & `TextToSpeech`
* **Phase 2 — Persistent Memory & Speed (`SQLite`):**
  Save user aliases (*"ghar"*, *"mummy"*, preferred apps), redacted audit telemetry, and macro replays for **2–3s** repeated tasks (0 LLM calls)
* **Phase 3 — 100% Standalone On-Device APK:**
  Move the full loop into a background Android `ForegroundService` — phone stays locked in the user's pocket with earbuds
* **Phase 4 — Next-Gen Capabilities & Scale:**
  Live Call Sidekick (passive drafts during phone calls), full-thread proactive triage, and Postgres + Redis when scaling to multi-user cloud

> *Speaker Note:* "Phase 1 is already spec'd and backend-ready — our team can connect the Kotlin app immediately."

---

## Slide 12 — Impact & Closing
**Making Smartphones Effortless, Safe & Accessible for Everyone**

* **Who wins:** Elderly parents, visually/motor-impaired users, and hundreds of millions of regional-language smartphone users
* **What's ready:** Working backend, verified security/PII layer, Zero-ADB protocol, Kotlin guide, and 60s live demo
* **Try it:** `cd mobilerun-agent && .venv\Scripts\python.exe -m scripts.demo`

> **Docs:** [README.md](mobilerun-agent/README.md) · [ARCHITECTURE_AND_PLAN.md](mobilerun-agent/ARCHITECTURE_AND_PLAN.md) · [KOTLIN_APP_GUIDE.md](mobilerun-agent/KOTLIN_APP_GUIDE.md) · [ZERO_ADB_PROTOCOL.md](mobilerun-agent/ZERO_ADB_PROTOCOL.md)
