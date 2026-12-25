package com.voiceos.app

import android.content.Intent
import android.net.Uri
import android.provider.Settings
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.rounded.PhoneAndroid
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.platform.LocalContext

@Composable
fun DeviceSetup(vm: MainViewModel) {
    val context = LocalContext.current
    fun open(action: String, data: String? = null) {
        runCatching { context.startActivity(Intent(action).apply { if (data != null) this.data = Uri.parse(data) }) }
    }
    Section(Icons.Rounded.PhoneAndroid, "Phone control") {
        Text("Lets your PC read the screen, tap, type and receive notifications.")
        Button({ open(Settings.ACTION_ACCESSIBILITY_SETTINGS) }) { Text("Enable accessibility") }
        Button({ open(Settings.ACTION_NOTIFICATION_LISTENER_SETTINGS) }) { Text("Allow notification access") }
        Button({ open(Settings.ACTION_REQUEST_IGNORE_BATTERY_OPTIMIZATIONS, "package:${context.packageName}") }) {
            Text("Ignore battery optimization")
        }
        TextButton({ vm.cycleLanguage() }) { Text("Voice language: ${vm.language} (tap to change)") }
    }
}
