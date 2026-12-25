package com.voiceos.app

import kotlinx.serialization.Serializable
import kotlinx.serialization.json.*
import okhttp3.*
import okhttp3.MediaType.Companion.toMediaType
import okhttp3.RequestBody.Companion.toRequestBody
import java.io.IOException
import java.util.concurrent.TimeUnit

@Serializable
data class Reply(
    val spoken_text: String,
    val awaiting_confirmation: Boolean = false,
    val is_payment: Boolean = false,
)

@Serializable
data class Health(
    val device: String,
    val adb_connected: Boolean,
    val apps_cached: Int,
    val remote_connected: Boolean = false,
    val execution_mode: String = "",
)

class Api(private val base: String, private val token: String) {
    // The agent can take a long time, so the default 10 s timeout is too short.
    private val client = OkHttpClient.Builder().readTimeout(5, TimeUnit.MINUTES).build()
    private val json = Json { ignoreUnknownKeys = true }

    private fun request(path: String) = Request.Builder().url(base.trimEnd('/') + path).apply {
        if (token.isNotBlank()) header("Authorization", "Bearer $token")
    }

    private fun <T> call(req: Request, parse: (String) -> T, done: (Result<T>) -> Unit) {
        client.newCall(req).enqueue(object : Callback {
            override fun onFailure(call: Call, e: IOException) = done(Result.failure(e))
            override fun onResponse(call: Call, response: Response) = done(runCatching {
                response.use {
                    check(it.isSuccessful) { "HTTP ${it.code}" }
                    parse(it.body!!.string())
                }
            })
        })
    }

    fun health(done: (Result<Health>) -> Unit) =
        call(request("/health").build(), { json.decodeFromString<Health>(it) }, done)

    /** path is /command, /confirm or /cancel */
    fun post(path: String, utterance: String?, done: (Result<Reply>) -> Unit) {
        val body = utterance?.let { buildJsonObject { put("utterance", it) }.toString() } ?: ""
        val req = request(path).post(body.toRequestBody("application/json".toMediaType())).build()
        call(req, { json.decodeFromString<Reply>(it) }, done)
    }

    fun events(onEvent: (String, JsonObject) -> Unit, onClosed: () -> Unit): WebSocket {
        val query = if (token.isBlank()) "" else "?token=$token"
        val req = Request.Builder().url(base.trimEnd('/') + "/ws/events" + query).build()
        return client.newWebSocket(req, object : WebSocketListener() {
            override fun onMessage(webSocket: WebSocket, text: String) {
                runCatching {
                    val o = json.parseToJsonElement(text).jsonObject
                    onEvent(o["type"]!!.jsonPrimitive.content, o["data"]!!.jsonObject)
                }
            }
            override fun onFailure(webSocket: WebSocket, t: Throwable, response: Response?) = onClosed()
            override fun onClosed(webSocket: WebSocket, code: Int, reason: String) = onClosed()
        })
    }
}
