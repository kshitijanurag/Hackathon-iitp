package com.voiceos.app

import android.annotation.SuppressLint
import android.app.*
import android.content.Intent
import android.content.pm.ServiceInfo
import android.graphics.PixelFormat
import android.graphics.drawable.GradientDrawable
import android.net.Uri
import android.os.Build
import android.os.IBinder
import android.provider.Settings
import android.view.*
import android.os.Handler
import android.os.Looper
import android.widget.*
import androidx.compose.foundation.layout.*
import androidx.compose.material3.MaterialTheme
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.ComposeView
import androidx.compose.ui.unit.dp
import androidx.lifecycle.*
import androidx.savedstate.*
import androidx.activity.ComponentActivity
import kotlin.math.abs

/** Shows the floating bubble, asking for the overlay permission first if needed. */
fun minimize(activity: ComponentActivity) {
    if (!Settings.canDrawOverlays(activity)) {
        Toast.makeText(activity, "Allow \"Display over other apps\", then tap again", Toast.LENGTH_LONG).show()
        activity.startActivity(Intent(Settings.ACTION_MANAGE_OVERLAY_PERMISSION,
            Uri.parse("package:${activity.packageName}")))
        return
    }
    activity.startForegroundService(Intent(activity, BubbleService::class.java))
    activity.moveTaskToBack(true)
}

/** Compose needs a lifecycle, which a service window does not have by itself. */
private class OverlayOwner : SavedStateRegistryOwner {
    val registry = LifecycleRegistry(this)
    private val saved = SavedStateRegistryController.create(this)
    override val lifecycle: Lifecycle get() = registry
    override val savedStateRegistry get() = saved.savedStateRegistry
    init {
        saved.performRestore(null)
        registry.currentState = Lifecycle.State.RESUMED
    }
}

class BubbleService : Service() {
    private val windows by lazy { getSystemService(WINDOW_SERVICE) as WindowManager }
    private val main = Handler(Looper.getMainLooper())
    private var root: View? = null
    private var owner: OverlayOwner? = null
    private var expanded = false
    private var wasThinking = false
    private var x = 40
    private var y = 250
    private var status: TextView? = null

    private val refresh = object : Runnable {
        override fun run() {
            val thinking = Session.vm?.orb == Orb.THINKING
            if (thinking != wasThinking) {
                wasThinking = thinking
                // Get out of the agent's way while it works, and come back with the reply.
                show(!thinking)
            }
            update()
            main.postDelayed(this, 300)
        }
    }

    override fun onBind(intent: Intent?): IBinder? = null

    override fun onStartCommand(intent: Intent?, flags: Int, startId: Int): Int {
        getSystemService(NotificationManager::class.java).createNotificationChannel(
            NotificationChannel("bubble", "Floating bubble", NotificationManager.IMPORTANCE_LOW))
        val notification = Notification.Builder(this, "bubble")
            .setSmallIcon(android.R.drawable.ic_btn_speak_now).setContentTitle("Voice OS is minimized").build()
        if (Build.VERSION.SDK_INT >= 34)
            startForeground(1, notification, ServiceInfo.FOREGROUND_SERVICE_TYPE_SPECIAL_USE)
        else startForeground(1, notification)
        if (root == null && Settings.canDrawOverlays(this)) {
            show(false)
            wasThinking = Session.vm?.orb == Orb.THINKING
            main.post(refresh)
        }
        return START_NOT_STICKY
    }

    private fun dp(v: Int) = (v * resources.displayMetrics.density).toInt()

    private fun label(value: String, color: Int, onClick: (() -> Unit)? = null) = TextView(this).apply {
        text = value
        textSize = 16f
        gravity = Gravity.CENTER
        setTextColor(color)
        if (onClick != null) setOnClickListener { onClick() }
    }

    private fun maximize() {
        startActivity(Intent(this, MainActivity::class.java)
            .addFlags(Intent.FLAG_ACTIVITY_NEW_TASK or Intent.FLAG_ACTIVITY_REORDER_TO_FRONT))
    }

    private fun remove() {
        root?.let { windows.removeView(it) }
        root = null
        owner?.registry?.currentState = Lifecycle.State.DESTROYED
        owner = null
    }

    /** Swaps between the status pill and the compact chat window. */
    private fun show(open: Boolean) {
        val vm = Session.vm ?: return stopSelf()
        remove()
        expanded = open
        val screen = resources.displayMetrics
        val ink = if (vm.dark) 0xFFFFFFFF.toInt() else 0xFF17172B.toInt()
        val panel = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            background = GradientDrawable().apply {
                setColor(if (vm.dark) 0xFF17172B.toInt() else 0xFFFFFFFF.toInt()) // fully opaque
                cornerRadius = dp(24).toFloat()
                setStroke(dp(1), 0xFF7C5CFF.toInt())
            }
            clipToOutline = true
            elevation = dp(10).toFloat()
        }
        val width = if (open) minOf(dp(330), screen.widthPixels * 82 / 100) else -2
        val height = if (open) minOf(dp(540), screen.heightPixels * 65 / 100) else -2
        var flags = WindowManager.LayoutParams.FLAG_LAYOUT_NO_LIMITS
        flags = flags or if (open) WindowManager.LayoutParams.FLAG_NOT_TOUCH_MODAL
            else WindowManager.LayoutParams.FLAG_NOT_FOCUSABLE
        val params = WindowManager.LayoutParams(width, height,
            WindowManager.LayoutParams.TYPE_APPLICATION_OVERLAY, flags, PixelFormat.TRANSLUCENT)
        params.gravity = Gravity.TOP or Gravity.START
        params.softInputMode = WindowManager.LayoutParams.SOFT_INPUT_ADJUST_PAN
        if (Build.VERSION.SDK_INT >= 34) params.setCanPlayMoveAnimation(false)
        if (open) {
            x = x.coerceIn(0, maxOf(0, screen.widthPixels - width))
            y = y.coerceIn(0, maxOf(0, screen.heightPixels - height - dp(48)))
        }
        params.x = x
        params.y = y

        val title = label("", ink).also { status = it }
        if (!open) {
            title.setPadding(dp(18), dp(14), dp(18), dp(14))
            panel.addView(title)
            drag(title, panel, params) { show(true) }
        } else {
            val bar = LinearLayout(this).apply { setPadding(dp(4), 0, dp(4), 0) }
            val size = LinearLayout.LayoutParams(dp(44), dp(48))
            bar.addView(label("\u26F6", ink) { maximize() }, size)
            bar.addView(label("\u2014", ink) { show(false) }, size)
            bar.addView(title, LinearLayout.LayoutParams(0, dp(48), 1f))
            bar.addView(label("\u2715", ink) { stopSelf() }, size)
            drag(title, panel, params) {}
            panel.addView(bar)
            val content = ComposeView(this).apply {
                setContent {
                    VoiceTheme(vm.dark) {
                        androidx.compose.material3.Surface(color = MaterialTheme.colorScheme.background) {
                            Box(Modifier.fillMaxSize().backdrop(MaterialTheme.colorScheme.background).padding(10.dp)) {
                                Home(vm, onMic = {
                                    // Android limits the mic in the background, so go full screen first.
                                    maximize()
                                    Handler(Looper.getMainLooper()).postDelayed({ vm.listen() }, 700)
                                })
                            }
                        }
                    }
                }
            }
            panel.addView(content, LinearLayout.LayoutParams(-1, 0, 1f))
        }
        owner = OverlayOwner().also {
            panel.setViewTreeLifecycleOwner(it)
            panel.setViewTreeSavedStateRegistryOwner(it)
        }
        windows.addView(panel, params)
        root = panel
        update()
    }

    private fun update() {
        val vm = Session.vm ?: return
        val text = when {
            vm.pending != null -> "\u26A0 Confirm needed"
            vm.orb == Orb.THINKING -> "\uD83E\uDDE0 Thinking\u2026"
            vm.orb == Orb.SPEAKING -> "\uD83D\uDD0A Replying"
            else -> if (expanded) "\u2501\u2501\u2501" else "\uD83C\uDF99 Droidrun"
        }
        if (status?.text?.toString() != text) status?.text = text
    }

    /** Moves the window freely; a touch that barely moves counts as a tap. */
    @SuppressLint("ClickableViewAccessibility")
    private fun drag(handle: View, window: View, params: WindowManager.LayoutParams, onTap: () -> Unit) {
        val slop = ViewConfiguration.get(this).scaledTouchSlop
        var startX = 0
        var startY = 0
        var downX = 0f
        var downY = 0f
        var moved = false
        var queued = false
        val move = Runnable {
            queued = false
            if (window.isAttachedToWindow) windows.updateViewLayout(window, params)
        }
        handle.setOnTouchListener { _, e ->
            when (e.action) {
                MotionEvent.ACTION_DOWN -> {
                    startX = params.x; startY = params.y; downX = e.rawX; downY = e.rawY; moved = false
                }
                MotionEvent.ACTION_MOVE -> {
                    val dx = e.rawX - downX
                    val dy = e.rawY - downY
                    if (abs(dx) > slop || abs(dy) > slop) moved = true
                    if (moved) {
                        val screen = resources.displayMetrics
                        params.x = (startX + dx.toInt()).coerceIn(0, maxOf(0, screen.widthPixels - window.width))
                        params.y = (startY + dy.toInt()).coerceIn(0, maxOf(0, screen.heightPixels - window.height))
                        x = params.x
                        y = params.y
                        // At most one window update per screen frame.
                        if (!queued) {
                            queued = true
                            window.postOnAnimation(move)
                        }
                    }
                }
                MotionEvent.ACTION_UP -> if (!moved) onTap()
            }
            true
        }
    }

    override fun onDestroy() {
        main.removeCallbacksAndMessages(null)
        remove()
    }
}
