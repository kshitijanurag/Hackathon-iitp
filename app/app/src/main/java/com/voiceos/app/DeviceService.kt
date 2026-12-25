package com.voiceos.app

import android.app.*
import android.content.Intent
import android.content.pm.ServiceInfo
import android.net.Uri
import android.os.*
import android.service.notification.NotificationListenerService
import android.service.notification.StatusBarNotification
import okhttp3.*
import org.json.*

/** Keeps the /ws/device socket alive. Socket state is only touched on the main thread. */
class DeviceService : Service() {
    companion object { var instance: DeviceService? = null }

    private val main = Handler(Looper.getMainLooper())
    private val client = OkHttpClient()
    private var socket: WebSocket? = null
    private var delay = 2000L
    private val reconnect = Runnable { connect() }
    private val ping = object : Runnable {
        override fun run() {
            send(JSONObject().put("type", "ping"))
            main.postDelayed(this, 15000)
        }
    }

    override fun onBind(intent: Intent?): IBinder? = null

    override fun onCreate() {
        instance = this
        getSystemService(NotificationManager::class.java).createNotificationChannel(
            NotificationChannel("device", "PC connection", NotificationManager.IMPORTANCE_LOW))
        val n = Notification.Builder(this, "device").setSmallIcon(android.R.drawable.stat_notify_sync)
            .setContentTitle("Voice OS: PC control link active").build()
        if (Build.VERSION.SDK_INT >= 34) startForeground(2, n, ServiceInfo.FOREGROUND_SERVICE_TYPE_SPECIAL_USE)
        else startForeground(2, n)
        main.post(ping)
    }

    override fun onStartCommand(intent: Intent?, flags: Int, startId: Int): Int {
        if (socket == null || intent?.action == "reconnect") connect()
        return START_STICKY
    }

    fun send(o: JSONObject) { socket?.send(o.toString()) }

    private fun connect() {
        main.removeCallbacks(reconnect)
        socket?.cancel()
        val prefs = securePrefs(this)
        val base = prefs.getString("url", null) ?: "http://127.0.0.1:8000"
        val token = prefs.getString("token", "").orEmpty()
        val url = base.trim().trimEnd('/') + "/ws/device" + if (token.isEmpty()) "" else "?token=${Uri.encode(token)}"
        val request = runCatching { Request.Builder().url(url).build() }.getOrNull() ?: return
        socket = client.newWebSocket(request, object : WebSocketListener() {
            override fun onOpen(webSocket: WebSocket, response: Response) {
                val apps = packageManager.getInstalledApplications(0).map { it.packageName }
                webSocket.send(JSONObject().put("type", "device_hello").put("device_name", Build.MODEL)
                    .put("android_sdk", Build.VERSION.SDK_INT).put("installed_packages", JSONArray(apps)).toString())
            }
            override fun onMessage(webSocket: WebSocket, text: String) { main.post {
                val c = runCatching { JSONObject(text) }.getOrNull() ?: return@post
                if (c.optString("type") == "pong") { delay = 2000; return@post }
                val reply: (JSONObject) -> Unit = { webSocket.send(it.toString()) }
                ControlService.instance?.handle(c, reply) ?: reply(JSONObject().put("type", "action_result")
                    .put("request_id", c.optString("request_id")).put("ok", false)
                    .put("error", "Accessibility service is off"))
            } }
            override fun onFailure(webSocket: WebSocket, t: Throwable, response: Response?) = retry(webSocket)
            override fun onClosing(webSocket: WebSocket, code: Int, reason: String) { webSocket.close(1000, null) }
            override fun onClosed(webSocket: WebSocket, code: Int, reason: String) = retry(webSocket)
        })
    }

    private fun retry(old: WebSocket) { main.post {
        if (socket === old) {
            socket = null
            main.postDelayed(reconnect, delay)
            delay = minOf(delay * 2, 30000)
        }
    } }

    override fun onDestroy() {
        instance = null
        main.removeCallbacksAndMessages(null)
        socket?.cancel()
        socket = null
    }
}

class NoticeListener : NotificationListenerService() {
    override fun onNotificationPosted(sbn: StatusBarNotification) {
        if (sbn.packageName == packageName || sbn.isOngoing) return
        val extras = sbn.notification.extras
        DeviceService.instance?.send(JSONObject().put("type", "notification").put("package", sbn.packageName)
            .put("title", extras.getCharSequence(Notification.EXTRA_TITLE)?.toString().orEmpty())
            .put("body", extras.getCharSequence(Notification.EXTRA_TEXT)?.toString().orEmpty()))
    }
}
