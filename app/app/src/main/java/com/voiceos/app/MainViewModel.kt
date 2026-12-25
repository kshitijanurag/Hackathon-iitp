package com.voiceos.app

import android.app.Application
import android.content.Intent
import android.os.Bundle
import android.os.Handler
import android.os.Looper
import android.speech.*
import android.speech.tts.TextToSpeech
import android.speech.tts.UtteranceProgressListener
import androidx.compose.runtime.*
import androidx.lifecycle.AndroidViewModel
import androidx.security.crypto.EncryptedSharedPreferences
import androidx.security.crypto.MasterKey
import kotlinx.serialization.json.jsonPrimitive
import okhttp3.WebSocket

data class Msg(val text: String, val mine: Boolean)

/** Lets the floating window share the chat while the app is in the background. */
object Session { var vm: MainViewModel? = null }

enum class Orb { IDLE, LISTENING, THINKING, SPEAKING }

class MainViewModel(app: Application) : AndroidViewModel(app) {
    private val main = Handler(Looper.getMainLooper())
    private val prefs = securePrefs(app)
    var language by mutableStateOf(prefs.getString("lang", "en-IN")!!)
    fun cycleLanguage() {
        language = if (language == "en-IN") "hi-IN" else "en-IN"
        prefs.edit().putString("lang", language).apply()
    }
    var url by mutableStateOf(prefs.getString("url", null) ?: "http://127.0.0.1:8000")
    var token by mutableStateOf(prefs.getString("token", "")!!)
    var dark by mutableStateOf(prefs.getBoolean("dark", true))
        private set
    fun toggleTheme() {
        dark = !dark
        prefs.edit().putBoolean("dark", dark).apply()
    }
    var orb by mutableStateOf(Orb.IDLE)
    val messages = mutableStateListOf<Msg>()
    private fun say(text: String) { messages.add(Msg(text, false)) }
    var health by mutableStateOf<Health?>(null)
    var pending by mutableStateOf<Reply?>(null)
    var secondsLeft by mutableIntStateOf(0)
    val notifications = mutableStateListOf<String>()
    var vaultLabels by mutableStateOf(labels())

    private var api = Api(url, token)
    private var socket: WebSocket? = null
    private var recognizer: SpeechRecognizer? = null
    private val tts: TextToSpeech = TextToSpeech(app) {}

    private val countdown = object : Runnable {
        override fun run() {
            if (--secondsLeft <= 0) { pending = null; say("Confirmation expired. Please ask again.") } else main.postDelayed(this, 1000)
        }
    }
    private val poll = object : Runnable {
        override fun run() {
            api.health { r -> main.post { health = r.getOrNull() } }
            if (socket == null) listenEvents()
            main.postDelayed(this, 5000)
        }
    }

    init {
        tts.setOnUtteranceProgressListener(object : UtteranceProgressListener() {
            override fun onStart(id: String?) {}
            override fun onDone(id: String?) { main.post { if (orb == Orb.SPEAKING) orb = Orb.IDLE } }
            @Deprecated("Deprecated in Java")
            override fun onError(id: String?) = onDone(id)
        })
        main.post(poll)
        Session.vm = this
    }

    private fun listenEvents() {
        lateinit var ws: WebSocket
        ws = api.events({ type, data -> main.post {
            val text = (data["brief"] ?: data["spoken_text"])?.jsonPrimitive?.content.orEmpty()
            if (type == "notification") notifications.add(0, text)
            if (type == "device_status") api.health { r -> main.post { health = r.getOrNull() } }
            if (type == "confirmation_required" && pending == null) {
                val pay = data["is_payment"]?.jsonPrimitive?.content == "true"
                ask(Reply(text, true, pay))
            }
        } }, { main.post { if (socket === ws) socket = null } })
        socket = ws
    }

    fun saveConnection() {
        prefs.edit().putString("url", url).putString("token", token).apply()
        socket?.cancel()
        socket = null
        getApplication<Application>().startForegroundService(
            Intent(getApplication(), DeviceService::class.java).setAction("reconnect"))
        runCatching { api = Api(url, token) }.onFailure { say("Invalid server URL.") }
    }

    private fun ask(reply: Reply) {
        pending = reply
        secondsLeft = 60
        main.removeCallbacks(countdown)
        main.postDelayed(countdown, 1000)
    }

    fun send(text: String) {
        val t = text.trim()
        if (t.isEmpty() || orb == Orb.THINKING) return
        val word = t.lowercase().trimEnd('.')
        if (pending != null && word == "confirm") return confirm()
        if (pending != null && word == "cancel") return cancel()
        messages.add(Msg(t, true))
        request("/command", t)
    }
    fun confirm() = answer("Confirm", "/confirm")
    fun cancel() = answer("Cancel", "/cancel")
    private fun answer(label: String, path: String) {
        if (orb == Orb.THINKING) return
        messages.add(Msg(label, true))
        request(path, null)
    }

    private fun request(path: String, utterance: String?) {
        if (orb == Orb.THINKING) return
        orb = Orb.THINKING
        pending = null
        main.removeCallbacks(countdown)
        runCatching {
            api.post(path, utterance) { result -> main.post {
                result.onSuccess {
                    say(it.spoken_text)
                    if (it.awaiting_confirmation) ask(it)
                    orb = Orb.SPEAKING
                    tts.speak(it.spoken_text, TextToSpeech.QUEUE_FLUSH, null, "reply")
                }.onFailure {
                    orb = Orb.IDLE
                    say("Could not reach the agent: ${it.message}")
                }
            } }
        }.onFailure { orb = Orb.IDLE; say("Bad request: ${it.message}") }
    }

    /** Call only after RECORD_AUDIO is granted. */
    fun listen() {
        if (orb == Orb.THINKING || orb == Orb.LISTENING) return
        if (!SpeechRecognizer.isRecognitionAvailable(getApplication())) {
            say("Speech recognition is not available. Type instead.")
            return
        }
        tts.stop()
        recognizer?.destroy()
        recognizer = SpeechRecognizer.createSpeechRecognizer(getApplication()).apply {
            setRecognitionListener(object : RecognitionListener {
                override fun onResults(results: Bundle) {
                    orb = Orb.IDLE
                    results.getStringArrayList(SpeechRecognizer.RESULTS_RECOGNITION)
                        ?.firstOrNull()?.let(::send)
                }
                override fun onError(error: Int) { orb = Orb.IDLE; say("Didn't catch that. Try again.") }
                override fun onReadyForSpeech(params: Bundle?) {}
                override fun onBeginningOfSpeech() {}
                override fun onRmsChanged(rmsdB: Float) {}
                override fun onBufferReceived(buffer: ByteArray?) {}
                override fun onEndOfSpeech() {}
                override fun onPartialResults(partialResults: Bundle?) {}
                override fun onEvent(eventType: Int, params: Bundle?) {}
            })
            startListening(Intent(RecognizerIntent.ACTION_RECOGNIZE_SPEECH)
                .putExtra(RecognizerIntent.EXTRA_LANGUAGE_MODEL, RecognizerIntent.LANGUAGE_MODEL_FREE_FORM)
                .putExtra(RecognizerIntent.EXTRA_LANGUAGE, language))
        }
        orb = Orb.LISTENING
    }

    private fun labels() = prefs.all.keys.filter { it.startsWith("cred:") }.map { it.removePrefix("cred:") }.sorted()
    fun saveSecret(label: String, secret: String) {
        prefs.edit().putString("cred:$label", secret).apply()
        vaultLabels = labels()
    }
    fun deleteSecret(label: String) {
        prefs.edit().remove("cred:$label").apply()
        vaultLabels = labels()
    }

    override fun onCleared() {
        Session.vm = null
        main.removeCallbacksAndMessages(null)
        socket?.cancel()
        recognizer?.destroy()
        tts.shutdown()
    }
}
