# Zero-ADB Remote Device Protocol (`WS /ws/device`)

Connect the Android app (`AccessibilityService` + `NotificationListenerService`) directly to the local PC backend over an **outbound WebSocket** — **zero ADB, zero USB cable, zero Developer Options required**.

* **Endpoint:** `ws://<PC_LAN_IP>:8000/ws/device` (append `?token=<API_AUTH_TOKEN>` if configured in `.env`)
* **Auto-Switch:** As soon as a phone connects to `/ws/device`, the backend switches `execution_mode` from `adb_fallback` to `remote_ws` (`GET /health`).

---

## 1. Phone → PC Messages

### A. `device_hello` (send once on connect)
```json
{
  "type": "device_hello",
  "device_name": "Samsung Galaxy A23",
  "android_sdk": 34,
  "installed_packages": ["com.whatsapp", "in.swiggy.android", "com.application.zomato"]
}
```
Populates `AppRegistry` on the backend without calling `adb shell pm list packages`.

### B. `screen_state` (reply to `get_screen`)
```json
{
  "type": "screen_state",
  "request_id": "a1b2c3d4e5f6",
  "package": "com.android.settings",
  "is_secure": false,
  "screenshot_b64": "<optional base64 JPEG from AccessibilityService.takeScreenshot()>",
  "ui_tree": [
    {
      "node_id": "n1",
      "text": "Battery",
      "desc": "",
      "is_password": false,
      "clickable": true,
      "bounds": [48, 920, 1032, 1080]
    }
  ]
}
```
* **Password Masking:** Set `is_password: true` on password fields and replace their text on-device before sending.
* **`FLAG_SECURE` Screens:** If `takeScreenshot()` fails due to a protected payment/UPI PIN screen, send `"is_secure": true` — the backend immediately pauses and triggers `request_user_input`.

### C. `action_result` (reply to action commands)
```json
{
  "type": "action_result",
  "request_id": "a1b2c3d4e5f6",
  "ok": true,
  "error": null
}
```

### D. `notification` (unsolicited push from `NotificationListenerService`)
```json
{
  "type": "notification",
  "package": "com.whatsapp",
  "title": "Rohan",
  "body": "Are you free at 8?"
}
```

### E. `ping` (heartbeat every 15s)
```json
{ "type": "ping" }
```
Server responds with `{ "type": "pong" }`.

---

## 2. PC → Phone Commands

Every command includes a `request_id` string that the phone echoes back in `screen_state` or `action_result`:

| `type` | Fields | Android Implementation |
| :--- | :--- | :--- |
| `get_screen` | `include_screenshot: bool` | Dump `rootInActiveWindow` tree + API 30+ `takeScreenshot()` |
| `tap` | `x, y, node_id?` | Try `ACTION_CLICK` on `node_id`; fallback to `dispatchGesture(x, y)` |
| `swipe` | `x1, y1, x2, y2, duration_ms` | `dispatchGesture` stroke path |
| `input_text` | `text, node_id?` | `ACTION_SET_TEXT` on focused/target node |
| `launch_app` | `package` | `packageManager.getLaunchIntentForPackage(pkg)` |
| `open_uri` | `uri, package?` | `startActivity(Intent(ACTION_VIEW, Uri.parse(uri)))` |
| `global_action` | `name: "back" \| "home" \| "recents"` | `performGlobalAction(...)` |
| `request_user_input` | `message` | Speak via TTS + show prompt for manual PIN/biometric entry |

---

## 3. Reliability Checklist (Android Side)

1. Run the OkHttp WebSocket client inside a **Foreground Service** with `REQUEST_IGNORE_BATTERY_OPTIMIZATIONS`.
2. Send `ping` every `15s` and auto-reconnect with exponential backoff (`2s → 4s → 8s → max 30s`).
3. Always mask `isPassword` fields **before** transmitting over Wi-Fi.
