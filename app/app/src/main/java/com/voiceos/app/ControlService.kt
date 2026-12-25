package com.voiceos.app

import android.accessibilityservice.*
import android.app.AlertDialog
import android.content.Intent
import android.graphics.*
import android.net.Uri
import android.os.*
import android.speech.tts.TextToSpeech
import android.util.Base64
import android.view.Display
import android.view.WindowManager
import android.view.accessibility.*
import org.json.*
import java.io.ByteArrayOutputStream
import java.util.concurrent.Executors

/** Carries out the PC's commands. All entry points run on the main thread. */
class ControlService : AccessibilityService() {
    companion object { var instance: ControlService? = null }

    private var nodes = mapOf<String, AccessibilityNodeInfo>()
    private val worker = Executors.newSingleThreadExecutor()
    private var tts: TextToSpeech? = null

    override fun onServiceConnected() { instance = this; tts = TextToSpeech(this) {} }
    override fun onAccessibilityEvent(event: AccessibilityEvent?) {}
    override fun onInterrupt() {}
    override fun onDestroy() { instance = null; tts?.shutdown(); worker.shutdown() }

    fun handle(c: JSONObject, reply: (JSONObject) -> Unit) {
        val id = c.optString("request_id")
        fun done(ok: Boolean, error: String? = null) = reply(JSONObject()
            .put("type", "action_result").put("request_id", id).put("ok", ok)
            .put("error", error ?: if (ok) JSONObject.NULL else "Action failed"))
        try {
            when (c.getString("type")) {
                "get_screen" -> screen(id, c.optBoolean("include_screenshot"), reply)
                "tap" -> {
                    val clicked = nodes[c.optString("node_id")]?.performAction(AccessibilityNodeInfo.ACTION_CLICK) == true
                    if (clicked) done(true) else {
                        val x = c.getDouble("x").toFloat()
                        val y = c.getDouble("y").toFloat()
                        gesture(Path().apply { moveTo(x, y) }, 60, ::done)
                    }
                }
                "swipe" -> gesture(Path().apply {
                    moveTo(c.getDouble("x1").toFloat(), c.getDouble("y1").toFloat())
                    lineTo(c.getDouble("x2").toFloat(), c.getDouble("y2").toFloat())
                }, c.optLong("duration_ms", 300).coerceIn(1, 10000), ::done)
                "input_text" -> {
                    val node = nodes[c.optString("node_id")]
                        ?: rootInActiveWindow?.findFocus(AccessibilityNodeInfo.FOCUS_INPUT)
                    val args = Bundle().apply {
                        putCharSequence(AccessibilityNodeInfo.ACTION_ARGUMENT_SET_TEXT_CHARSEQUENCE, c.getString("text"))
                    }
                    done(node?.performAction(AccessibilityNodeInfo.ACTION_SET_TEXT, args) == true)
                }
                "launch_app" -> {
                    val intent = packageManager.getLaunchIntentForPackage(c.getString("package"))
                    if (intent == null) done(false, "App not found") else {
                        startActivity(intent.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK))
                        done(true)
                    }
                }
                "open_uri" -> {
                    val uri = c.getString("uri")
                    // Android "intent:" links need parsing. Only activities open to browsers are allowed.
                    val intent = if (uri.startsWith("intent:")) Intent.parseUri(uri, Intent.URI_INTENT_SCHEME)
                        .apply { component = null; selector = null }
                    else Intent(Intent.ACTION_VIEW, Uri.parse(uri))
                    if (!c.isNull("package") && c.optString("package").isNotEmpty()) intent.setPackage(c.getString("package"))
                    startActivity(intent.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK))
                    done(true)
                }
                "global_action" -> done(performGlobalAction(when (c.getString("name")) {
                    "back" -> GLOBAL_ACTION_BACK
                    "home" -> GLOBAL_ACTION_HOME
                    "recents" -> GLOBAL_ACTION_RECENTS
                    else -> return done(false, "Unknown action").let {}
                }))
                "request_user_input" -> {
                    val message = c.optString("message")
                    tts?.speak(message, TextToSpeech.QUEUE_FLUSH, null, "ask")
                    AlertDialog.Builder(this, android.R.style.Theme_Material_Dialog_Alert)
                        .setTitle("Your action is needed")
                        .setMessage("$message\n\nEnter your PIN or use biometrics yourself.")
                        .setPositiveButton("OK", null).create()
                        .apply { window?.setType(WindowManager.LayoutParams.TYPE_ACCESSIBILITY_OVERLAY) }.show()
                    done(true)
                }
                else -> done(false, "Unknown command")
            }
        } catch (e: Exception) {
            done(false, e.message ?: e.javaClass.simpleName)
        }
    }

    private fun gesture(path: Path, ms: Long, done: (Boolean, String?) -> Unit) {
        val stroke = GestureDescription.Builder()
            .addStroke(GestureDescription.StrokeDescription(path, 0, ms)).build()
        val sent = dispatchGesture(stroke, object : GestureResultCallback() {
            override fun onCompleted(d: GestureDescription?) = done(true, null)
            override fun onCancelled(d: GestureDescription?) = done(false, "Gesture cancelled")
        }, null)
        if (!sent) done(false, "Gesture rejected")
    }

    private fun screen(id: String, shot: Boolean, reply: (JSONObject) -> Unit) {
        val tree = JSONArray()
        val found = HashMap<String, AccessibilityNodeInfo>()
        val root = rootInActiveWindow
        fun walk(n: AccessibilityNodeInfo?) {
            if (n == null || tree.length() >= 150) return
            val text = n.text?.toString().orEmpty()
            val desc = n.contentDescription?.toString().orEmpty()
            if (n.isVisibleToUser && (text.isNotEmpty() || desc.isNotEmpty() || n.isClickable || n.isEditable || n.isPassword)) {
                val key = "n${tree.length() + 1}"
                val r = Rect().also { n.getBoundsInScreen(it) }
                found[key] = n
                tree.put(JSONObject().put("node_id", key)
                    .put("text", if (n.isPassword) "***" else text)
                    .put("desc", if (n.isPassword) "***" else desc)
                    .put("is_password", n.isPassword).put("clickable", n.isClickable)
                    .put("bounds", JSONArray(listOf(r.left, r.top, r.right, r.bottom))))
            }
            for (i in 0 until n.childCount) walk(n.getChild(i))
        }
        walk(root)
        nodes = found
        val pkg = root?.packageName?.toString().orEmpty()
        fun send(secure: Boolean, image: String?) {
            val o = JSONObject().put("type", "screen_state").put("request_id", id)
                .put("package", pkg).put("is_secure", secure)
                .put("ui_tree", if (secure) JSONArray() else tree)
            if (!secure) o.put("screenshot_b64", image ?: JSONObject.NULL)
            reply(o)
        }
        if (!shot || Build.VERSION.SDK_INT < 30) return send(false, null)
        takeScreenshot(Display.DEFAULT_DISPLAY, worker, object : TakeScreenshotCallback {
            override fun onSuccess(result: ScreenshotResult) {
                val image = runCatching {
                    result.hardwareBuffer.use { buffer ->
                        val full = Bitmap.wrapHardwareBuffer(buffer, result.colorSpace)!!
                            .copy(Bitmap.Config.ARGB_8888, false)
                        val small = Bitmap.createScaledBitmap(full, 720, full.height * 720 / full.width, true)
                        val out = ByteArrayOutputStream()
                        small.compress(Bitmap.CompressFormat.JPEG, 60, out)
                        Base64.encodeToString(out.toByteArray(), Base64.NO_WRAP)
                    }
                }.getOrNull()
                send(false, image)
            }
            // The secure-window code is reported from Android 14 (API 34).
            override fun onFailure(code: Int) =
                send(Build.VERSION.SDK_INT >= 34 && code == ERROR_TAKE_SCREENSHOT_SECURE_WINDOW, null)
        })
    }
}
