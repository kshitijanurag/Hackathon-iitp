# Frontend & OS-Hooks Integration Guide (Backend v0.3.0)

Complete guide for wiring the **Kotlin / Jetpack Compose Android app** to the **autonomous, OS-event-driven backend (`src/api/server.py` v0.3.0)**.

---

## 1. Start the Backend

```powershell
cd mobilerun-agent
.venv\Scripts\python.exe -m src.main --mode api --host 0.0.0.0 --port 8000
```

* **Over USB (dev):** `adb reverse tcp:8000 tcp:8000` → app connects to `http://127.0.0.1:8000` & `ws://127.0.0.1:8000`.
* **Over Wi-Fi (Zero-ADB):** app connects to `http://<PC_LAN_IP>:8000` & `ws://<PC_LAN_IP>:8000`.
* **Auth (if `API_AUTH_TOKEN` is set in `.env`):**
  * REST header: `Authorization: Bearer <token>`
  * WebSocket query: `?token=<token>`

---

## 2. Complete API Contract (v0.3.0)

### REST Endpoints
| Method & Path | Purpose | Body / Response |
| :--- | :--- | :--- |
| `GET /health` | Live status + mode + pending insights | `{"status":"ok","version":"0.3.0","execution_mode":"remote_ws\|adb_fallback","remote_connected":true,"adb_connected":false,"device":"...","apps_cached":8,"awaiting_confirmation":false,"pending_insights":2}` |
| `POST /command` | Run a voice/text command | Req: `{"utterance":"..."}` → Res: `{"spoken_text":"...","awaiting_confirmation":false,"is_payment":false,"outcomes":[...]}` |
| `POST /confirm` | Confirm staged high-risk/payment action | Empty body → `CommandResponse` |
| `POST /cancel` | Cancel staged action | Empty body → `CommandResponse` |
| `POST /events` | Inject an `OSEvent` over HTTP (optional fallback to WS) | Req: `OSEvent` JSON → Res: `{"accepted":true,"insight":{...}\|null}` |
| `GET /insights` | List proactive insights | Query: `?limit=30&urgency=critical\|actionable\|digest&status_filter=pending\|executed\|dismissed` → `{"insights":[...]}` |
| `POST /insights/{id}/approve` | Execute insight's `suggested_action` (uses fast `reply_notification` if available!) | Empty body → `{"ok":true,"spoken_text":"...","method":"remote_input"}` |
| `POST /insights/{id}/dismiss` | Dismiss an insight card | Empty body → `{"ok":true,"insight_id":"...","status":"dismissed"}` |
| `GET /context` | View live redacted WorldState | `{"device_state":{...},"upcoming_calendar":[...],"recent_events":[...],"user_preferences":{...}}` |
| `PUT /preferences` | Save language, aliases & autonomy toggles | Req: `{"preferences":{"language":"Hinglish","quiet_hours":"on","auto_power_saver":"on","home":"...","mom":"..."}}` |

### WebSocket 1: `WS /ws/events` (UI & TTS Updates)
Events pushed from PC → Android UI:
```json
{ "type": "device_status", "data": { "connected": true, "mode": "remote_ws" } }
{ "type": "utterance", "data": { "text": "..." } }
{ "type": "reply", "data": { "spoken_text": "...", "awaiting_confirmation": false, "is_payment": false } }
{ "type": "confirmation_required", "data": { "spoken_text": "...", "awaiting_confirmation": true, "is_payment": true } }
{ "type": "proactive_insight", "data": {
    "insight_id": "abc123",
    "event_type": "notification",
    "urgency": "critical | actionable | digest | silent",
    "autonomy_level": "L0_silent | L1_auto | L2_suggest | L3_gate",
    "spoken_brief": "Mom dinner ke baare me pooch rahi hain — aapka meeting 8:30 tak hai, 9 baje reply kar du?",
    "is_scam_warning": false,
    "is_payment": false,
    "suggested_action": { "action_type": "reply_notification", "target": "notif_key", "payload": "9 baje tak aa jaunga", "risk_level": "medium" }
  }
}
{ "type": "auto_action_executed", "data": { "insight_id": "xyz", "ok": true, "summary": "Power saving enabled." } }
```

### WebSocket 2: `WS /ws/device` (OS Hooks & AccessibilityService)
See [ZERO_ADB_PROTOCOL.md](./ZERO_ADB_PROTOCOL.md) for the exact schemas (`device_hello`, `os_event`, `screen_state`, `action_result`, `ping`/`pong`, plus PC commands `get_screen`, `tap`, `swipe`, `input_text`, `launch_app`, `open_uri`, `global_action`, `reply_notification`, `sync_calendar`, `request_user_input`).

---

## 3. UI Screens to Build (5 Clean Compose Screens)

1. **Voice Home (`VoiceHomeScreen`)**
   * Status pill from `GET /health` + `device_status` WS (`Zero-ADB Live` green dot vs `ADB Fallback` vs `Offline`).
   * Large accessible **Voice Orb** (for elderly/visually-impaired users, minimum 96dp touch target + haptic feedback + `contentDescription`).
   * Single clean **spoken summary card** showing the latest `spoken_text` (never raw logs).
   * Quick action chips (`Battery & Wi-Fi`, `Upcoming Schedule`, `Read Insights`).
2. **Proactive Insights Feed (`InsightsScreen`)**
   * Loads `GET /insights` + appends live `proactive_insight` events from `WS /ws/events`.
   * Color-coded urgency badge:
     * **Red banner (`is_scam_warning == true`):** *"Suspicious Message — Do Not Share OTP/PIN"* (no approve button!).
     * **Amber (`L3_gate` / `is_payment == true`):** Requires explicit manual confirmation.
     * **Blue (`L2_suggest` / `actionable`):** Shows **Approve** (`POST /insights/{id}/approve`) and **Dismiss** (`POST /insights/{id}/dismiss`).
     * **Green toast (`auto_action_executed`):** *"Battery low — Power saving enabled automatically."*
   * Speak `critical` & `actionable` `spoken_brief`s aloud automatically via Android `TextToSpeech` (respecting device volume & active call).
3. **60s Payment / High-Risk Confirmation Sheet (`ConfirmationBottomSheet`)**
   * Opens automatically on `confirmation_required` WS event or `awaiting_confirmation == true`.
   * Red/amber Payment Gateway warning + note that UPI PIN/biometrics require manual entry on `FLAG_SECURE` screens.
   * 60-second countdown bar + large **Confirm** / **Cancel** buttons + voice *"confirm"* / *"cancel"*.
4. **Live OS Context View (`ContextScreen`)**
   * Calls `GET /context` to show connected status: **Battery %, Network, Upcoming 24h Calendar events, Active Call state, and Saved Preferences**. Great for showing judges that the agent actually *sees* the whole phone context!
5. **Autonomy & Privacy Settings (`SettingsScreen`)**
   * Uses `PUT /preferences` for:
     * **Preferred Language:** `Hinglish`, `Hindi`, `Marathi`, `Tamil`, `English`
     * **Quiet Hours (11 PM – 7 AM):** Toggle `on`/`off`
     * **Auto Power Saver (≤15% battery):** Toggle `on`/`off`
     * **Personal Aliases:** `home`, `office`, `mom` (so users speak naturally without full addresses/names!)
   * Links to Android system settings screens to grant: **Accessibility Service**, **Notification Access**, **Calendar**, **Battery Unrestricted**, and **Default Digital Assistant** (`RoleManager.ROLE_ASSISTANT`).

---

## 4. Android OS Hooks to Implement (Kotlin Checklist)

### A. Calendar Sync (`ContentObserver` on `CalendarContract`)
* Request `READ_CALENDAR`.
* Register a `ContentObserver` on `CalendarContract.Events.CONTENT_URI` + run once on connect and on `sync_calendar` command.
* Query `CalendarContract.Instances` for the next 24 hours and send `os_event` with `event_type: "calendar_sync"` and `metadata: {"events": [...]}` (`start_ts` / `end_ts` in **Unix epoch seconds**).

### B. Notification Listener + Fast-Path `RemoteInput`
* In `NotificationListenerService.onNotificationPosted(sbn)`:
  * Ignore ongoing/group-summary/self notifications.
  * Inspect `sbn.notification.actions` for any action with non-empty `remoteInputs`; cache `sbn.key -> action` in memory!
  * Send `os_event` (`event_type: "notification"`, `source: sbn.packageName`, `title`, `body`, `metadata: {"notification_key": sbn.key, "has_inline_reply": cached}`).
* When PC sends `{"type": "reply_notification", "notification_key": key, "text": "..."}`:
  * Fill the cached `RemoteInput` bundle with `text`, fire `action.actionIntent.send(...)`, and return `action_result` (`ok: true`) — **<0.3s, 0 screen taps!**

### C. Battery, Network & Call State Observers
* **`BroadcastReceiver` (`ACTION_BATTERY_CHANGED`):** Emit `os_event` (`event_type: "battery"`, `metadata: {"level": pct, "charging": isCharging}`) only when level drops by ≥5% or crosses ≤15% or charging flips.
* **`ConnectivityManager.NetworkCallback`:** Emit `os_event` (`event_type: "network"`, `metadata: {"connected": true/false, "transport": "wifi"|"cellular"|"none"}`).
* **`TelephonyCallback.CallStateListener` (API 31+):** Emit `os_event` (`event_type: "call_state"`, `metadata: {"state": "idle"|"ringing"|"offhook"}`) so the backend automatically suppresses non-critical voice alerts during calls!

### D. Register as System Assistant (`VoiceInteractionService` — Optional OS-Level Upgrade)
* Declaring a minimal `VoiceInteractionService` lets users pick your app as **Settings → Default Apps → Digital Assistant app**, launching the Voice Orb from the hardware power-button hold / corner swipe.

---

## 5. Error-Free Android Permissions & Edge-Case Checklist

1. **Always check `POST_NOTIFICATIONS`** (Android 13+) for the Foreground Service notification.
2. **Never send raw passwords over Wi-Fi:** mask `node.isPassword == true` to `"***"` on-device before transmitting `screen_state`.
3. **Never block the UI thread:** run OkHttp, `CalendarContract` queries, and JPEG screenshot compression on `Dispatchers.IO`.
4. **Always use epoch *seconds* (not milliseconds)** for `timestamp`, `start_ts`, and `end_ts`.
5. **Handle `onClosed`/`onFailure` with exponential backoff** (`2s → 4s → 8s → 30s`) and send `{"type": "ping"}` every `15s`.
6. **Send `device_hello` immediately** on every `WS /ws/device` reconnect so `AppRegistry` stays synced.

---

## 6. Copy-Paste Prompt for Your Friend's Coding Agent

```text
Update my Kotlin Jetpack Compose Android app to integrate cleanly with our v0.3.0 Zero-ADB autonomous backend (`mobilerun-agent/src/api/server.py`) following `mobilerun-agent/FRONTEND_OS_INTEGRATION_GUIDE.md` and `mobilerun-agent/ZERO_ADB_PROTOCOL.md`.

Implement:
1. REST client (`VoiceOsApiClient.kt`) with optional Bearer token auth covering:
   - GET /health, POST /command, POST /confirm, POST /cancel
   - GET /insights, POST /insights/{id}/approve, POST /insights/{id}/dismiss
   - GET /context, PUT /preferences, POST /events
2. Events WebSocket (`WS /ws/events` + optional `?token=`): handle `device_status`, `utterance`, `reply`, `confirmation_required` (60s bottom sheet with payment banner), `proactive_insight` (urgency badges + scam warning banner + TTS speak), and `auto_action_executed`.
3. Device WebSocket (`WS /ws/device` + optional `?token=`) inside a ForegroundService with 15s `ping`/`pong` and exponential backoff reconnect:
   - Send `device_hello` on connect (`device_name`, `android_sdk`, `installed_packages`).
   - Stream `os_event` frames (epoch seconds!) for:
     a) `NotificationListenerService` notifications (cache `RemoteInput` reply actions by `sbn.key`, set `has_inline_reply` & `notification_key`)
     b) `CalendarContract.Instances` next 24h (`calendar_sync`) via `ContentObserver` and on `sync_calendar` command
     c) `ACTION_BATTERY_CHANGED` (`battery`: `level`, `charging`) throttled on ≥5% change / ≤15% / charging flip
     d) `ConnectivityManager.NetworkCallback` (`network`: `connected`, `transport`)
     e) `TelephonyCallback` (`call_state`: `idle|ringing|offhook`)
   - Handle PC commands echoing `request_id`: `get_screen` (mask `isPassword` on-device, API 30+ `takeScreenshot`, detect `FLAG_SECURE` -> `is_secure: true`), `tap` (`ACTION_CLICK` -> `dispatchGesture` fallback), `swipe`, `input_text`, `launch_app`, `open_uri`, `global_action`, `reply_notification` (cached `RemoteInput`), `sync_calendar`, and `request_user_input` (TTS + prompt).
4. Build the 5 accessible Compose screens: VoiceHomeScreen (large 96dp orb + SpeechRecognizer + TTS), InsightsScreen (Approve/Dismiss + Scam warning), ConfirmationBottomSheet (60s timer), ContextScreen (live battery/network/calendar), and SettingsScreen (language, quiet_hours, auto_power_saver, aliases + system permission shortcuts).
5. Keep all IO/screenshot work off the main thread, catch `ActivityNotFoundException` safely, and include `usesCleartextTraffic="true"` for local Wi-Fi dev.
```
