# Kotlin Android App Guide — Phone OS for Voice

Detailed blueprint for building and shipping the **Kotlin (Jetpack Compose)** Android app that connects to the `mobilerun-agent` backend (`src/api/server.py`) now, and scales to a 100% standalone on-device app later.

---

## 1. Recommended Kotlin Stack

* **UI:** Jetpack Compose + Material 3 (`NavigationBar`, `ModalBottomSheet` for confirmations)
* **Networking:** `OkHttp3` (REST + WebSocket `/ws/events`) + `kotlinx.serialization` (or `Gson`)
* **Voice I/O (Free On-Device Option):** Android `SpeechRecognizer` (STT) + Android `TextToSpeech` (TTS) — zero extra API cost and works offline with downloaded Hindi/English packs
* **Security / Local Vault:** `androidx.security:security-crypto` (`EncryptedSharedPreferences` backed by Android Keystore)
* **Min SDK:** API 26+ (Android 8.0) | **Target SDK:** API 34 (Android 14)

### Required AndroidManifest Permissions
```xml
<uses-permission android:name="android.permission.INTERNET" />
<uses-permission android:name="android.permission.RECORD_AUDIO" />
<uses-permission android:name="android.permission.FOREGROUND_SERVICE" />
<uses-permission android:name="android.permission.FOREGROUND_SERVICE_MICROPHONE" />
```

---

## 2. Backend Connection Setup (Laptop ↔ Phone)

Start the backend on your laptop:
```powershell
cd mobilerun-agent
.venv\Scripts\python.exe -m src.main --mode api --port 8000
```

* **Over USB (Recommended for dev):** Run `adb reverse tcp:8000 tcp:8000` so the Kotlin app can simply call `http://127.0.0.1:8000` and `ws://127.0.0.1:8000/ws/events`.
* **Over Same Wi-Fi:** Use `http://<LAPTOP_LAN_IP>:8000`.
* **Android Emulator:** Use `http://10.0.2.2:8000`.

---

## 3. Exact Backend API Contract (`server.py` v0.2.0)

If `API_AUTH_TOKEN` is set in `mobilerun-agent/.env`, include:
* **HTTP Header:** `Authorization: Bearer <API_AUTH_TOKEN>`
* **WebSocket Query:** `ws://127.0.0.1:8000/ws/events?token=<API_AUTH_TOKEN>`

### Endpoints
| Method & Path | Request Body | Response Body |
| :--- | :--- | :--- |
| `GET /health` | — | `{"status":"ok","device":"RZCW91KZ51N","adb_connected":true,"apps_cached":5,"awaiting_confirmation":false}` |
| `POST /command` | `{"utterance": "Bhai battery check karo"}` | `{"spoken_text": "...", "awaiting_confirmation": false, "is_payment": false, "outcomes": [...]}` |
| `POST /confirm` | — | `{"spoken_text": "...", "awaiting_confirmation": false, "is_payment": true, "outcomes": [...]}` |
| `POST /cancel` | — | `{"spoken_text": "Okay, cancelled.", "awaiting_confirmation": false, "is_payment": false}` |

### WebSocket Events (`WS /ws/events`)
```json
{ "type": "utterance", "data": { "text": "OTP [REDACTED_CODE]..." } }
{ "type": "reply", "data": { "spoken_text": "Battery 100% hai.", "awaiting_confirmation": false, "is_payment": false } }
{ "type": "confirmation_required", "data": { "spoken_text": "Payment gateway detected...", "awaiting_confirmation": true, "is_payment": true } }
{ "type": "notification", "data": { "brief": "New notification from com.whatsapp...", "app": "com.whatsapp" } }
```
*(All payloads are already scrubbed by `PIIGuard` on the backend before broadcast.)*

---

## 4. UI Screens to Build (Static First → Wire API)

### Screen 1: Voice Assistant Home (`VoiceHomeScreen`)
* **Top Status Pill:** Green dot when `adb_connected == true`, showing connected device (`RZCW91KZ51N`) and cached app count.
* **Center Animated Voice Orb:**
  * States: `IDLE` → `LISTENING` (mic active) → `THINKING` (agent executing on phone) → `SPEAKING` (TTS playing).
  * Tap to speak (uses `SpeechRecognizer`) or type a quick command in a bottom input bar for silent testing.
* **1-Sentence Response Card:** Displays `spoken_text` in clean typography (never raw logs or step numbers).
* **Quick Dialect Chips:** *"Battery check karo"*, *"Office group mute karo"*, *"Mummy ko message bhejo"*.

### Screen 2: Payment & High-Risk Confirmation Sheet (`ConfirmationBottomSheet`)
* **Trigger:** Automatically opens when `awaiting_confirmation == true` or `WS` receives `confirmation_required`.
* **Visuals:**
  * If `is_payment == true`: Show a **Payment Gateway Guard** banner (amber/red) + warning that UPI PIN/biometrics require manual completion if the gateway blocks automation.
  * **60-Second Countdown Bar:** Mirrors backend `CONFIRMATION_TTL_S = 60.0` (auto-dismisses when expired).
  * **Actions:** Large **Confirm** (`POST /confirm`) and **Cancel** (`POST /cancel`) buttons (also controllable by saying *"confirm"* / *"cancel"*).

### Screen 3: Proactive Notification Feed (`NotificationsScreen`)
* Displays live redacted 1-sentence briefs from `WS /ws/events` (`type == "notification"`).
* Each card has a **"Reply by Voice"** button that pre-fills `POST /command`.

### Screen 4: Security & Vault Settings (`SecurityVaultScreen`)
* Shows active protections:
  * **PII Redaction (`PIIGuard`):** ON (OTPs, cards, UPI IDs, Aadhaar, PAN, phones redacted)
  * **Screen Masking (`--mask`):** ON (password fields & vault values blacked out)
  * **Payment Gatekeeper:** Always require explicit confirmation
* **Local Credential Vault UI:** Lets the user store app login labels in `EncryptedSharedPreferences` (secrets stay on-device; never sent to LLM prompts).

---

## 5. Starter Kotlin Client Code (`VoiceOsApiClient.kt`)

```kotlin
package com.voiceos.app.data

import kotlinx.serialization.Serializable
import kotlinx.serialization.json.Json
import okhttp3.*
import okhttp3.MediaType.Companion.toMediaType
import okhttp3.RequestBody.Companion.toRequestBody

@Serializable
data class CommandRequest(val utterance: String)

@Serializable
data class CommandResponse(
    val spoken_text: String,
    val awaiting_confirmation: Boolean,
    val is_payment: Boolean = false,
    val outcomes: List<String>? = null
)

@Serializable
data class HealthResponse(
    val status: String,
    val device: String,
    val adb_connected: Boolean,
    val apps_cached: Int,
    val awaiting_confirmation: Boolean
)

class VoiceOsApiClient(
    private val baseUrl: String = "http://127.0.0.1:8000",
    private val authToken: String? = null
) {
    private val client = OkHttpClient()
    private val json = Json { ignoreUnknownKeys = true }
    private val jsonMedia = "application/json; charset=utf-8".toMediaType()

    private fun Request.Builder.withAuth(): Request.Builder = apply {
        if (!authToken.isNullOrBlank()) {
            addHeader("Authorization", "Bearer $authToken")
        }
    }

    fun sendCommand(utterance: String, onResult: (Result<CommandResponse>) -> Unit) {
        val body = json.encodeToString(CommandRequest.serializer(), CommandRequest(utterance))
            .toRequestBody(jsonMedia)
        val req = Request.Builder().url("$baseUrl/command").withAuth().post(body).build()
        executeCall(req, onResult)
    }

    fun confirmAction(onResult: (Result<CommandResponse>) -> Unit) {
        val req = Request.Builder().url("$baseUrl/confirm").withAuth().post("".toRequestBody(null)).build()
        executeCall(req, onResult)
    }

    fun cancelAction(onResult: (Result<CommandResponse>) -> Unit) {
        val req = Request.Builder().url("$baseUrl/cancel").withAuth().post("".toRequestBody(null)).build()
        executeCall(req, onResult)
    }

    private fun executeCall(req: Request, onResult: (Result<CommandResponse>) -> Unit) {
        client.newCall(req).enqueue(object : Callback {
            override fun onFailure(call: Call, e: java.io.IOException) = onResult(Result.failure(e))
            override fun onResponse(call: Call, response: Response) {
                response.use {
                    if (!it.isSuccessful) {
                        onResult(Result.failure(IllegalStateException("HTTP ${it.code}")))
                        return
                    }
                    val parsed = json.decodeFromString(CommandResponse.serializer(), it.body!!.string())
                    onResult(Result.success(parsed))
                }
            }
        })
    }

    fun connectEvents(listener: WebSocketListener): WebSocket {
        val wsUrl = baseUrl.replaceFirst("http", "ws") + "/ws/events" +
            if (!authToken.isNullOrBlank()) "?token=$authToken" else ""
        return client.newWebSocket(Request.Builder().url(wsUrl).build(), listener)
    }
}
```

---

## 6. Shipping Path: From Companion App to Standalone On-Device

1. **Phase 1 (Hackathon MVP — Now):** Friend builds the 4 Compose screens with static mock data → wires `VoiceOsApiClient` to `--mode api` via `adb reverse tcp:8000 tcp:8000` → uses Android `SpeechRecognizer` + `TextToSpeech` for free on-device voice I/O.
2. **Phase 2 (Standalone APK — Zero Laptop):** Replace `VoiceOsApiClient` with an on-device repository calling Gemini Live WSS directly from Kotlin + `mobilerun-portal`'s `AccessibilityService` and `NotificationListenerService`.
