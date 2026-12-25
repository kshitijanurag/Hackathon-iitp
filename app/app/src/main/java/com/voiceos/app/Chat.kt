package com.voiceos.app

import android.Manifest
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.animation.core.*
import androidx.compose.foundation.*
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.lazy.*
import androidx.compose.foundation.shape.*
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.automirrored.rounded.*
import androidx.compose.material.icons.rounded.*
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.*
import androidx.compose.ui.graphics.*
import androidx.compose.ui.unit.*

private val Gradient = Brush.linearGradient(listOf(Color(0xFF7C5CFF), Color(0xFF22A7EE)))

@Composable
/** onMic is set only by the floating window, which gets the compact layout. */
fun Home(vm: MainViewModel, onMic: (() -> Unit)? = null) {
    val compact = onMic != null
    var typed by remember { mutableStateOf("") }
    val speak: () -> Unit = onMic ?: run {
        val mic = rememberLauncherForActivityResult(ActivityResultContracts.RequestPermission()) {
            if (it) vm.listen()
        }
        val ask: () -> Unit = { mic.launch(Manifest.permission.RECORD_AUDIO) }
        ask
    }
    val thinking = vm.orb == Orb.THINKING
    val list = rememberLazyListState()
    LaunchedEffect(vm.messages.size, thinking) {
        val count = vm.messages.size + if (thinking) 1 else 0
        if (count > 0) list.animateScrollToItem(count - 1)
    }
    Column(Modifier.fillMaxSize(), horizontalAlignment = Alignment.CenterHorizontally) {
        val h = vm.health
        val online = h != null && (h.remote_connected || h.adb_connected)
        if (!compact) Row(verticalAlignment = Alignment.CenterVertically) {
            Box(Modifier.size(8.dp).background(if (online) Color(0xFF34D399) else Color(0xFFFB7185), CircleShape))
            Text(if (online) if (thinking) "  Executing…" else if (h!!.remote_connected) "  Connected · Zero-ADB" else "  Connected · ADB" else if (h != null) "  Phone not connected" else "  Disconnected from PC",
                style = MaterialTheme.typography.labelMedium)
        }
        if (vm.messages.isEmpty() && compact) {
            Box(Modifier.weight(1f), contentAlignment = Alignment.Center) { Text("How can I help?") }
        } else if (vm.messages.isEmpty()) {
            Column(Modifier.weight(1f).fillMaxWidth().verticalScroll(rememberScrollState()),
                Arrangement.Center, Alignment.CenterHorizontally) {
                Box(Modifier.padding(16.dp).size(130.dp).clip(CircleShape).background(Gradient).clickable { speak() },
                    contentAlignment = Alignment.Center) {
                    Icon(Icons.Rounded.Mic, "Speak", Modifier.size(56.dp), tint = Color.White)
                }
                Text("How can I help?", style = MaterialTheme.typography.titleLarge)
                Text("Tap the mic or type below", style = MaterialTheme.typography.bodyMedium)
            }
        } else LazyColumn(Modifier.weight(1f).fillMaxWidth(), list,
            contentPadding = PaddingValues(vertical = 12.dp), verticalArrangement = Arrangement.spacedBy(10.dp)) {
            items(vm.messages) { Bubble(it) }
            if (thinking) item { Thinking() }
        }
        if (compact && vm.pending != null) Row(horizontalArrangement = Arrangement.spacedBy(12.dp)) {
            OutlinedButton({ vm.cancel() }) { Text("Cancel") }
            Button({ vm.confirm() }) { Text("Confirm") }
        }
        Row(Modifier.horizontalScroll(rememberScrollState()), Arrangement.spacedBy(8.dp)) {
            Chip(Icons.Rounded.BatteryChargingFull, "Battery check karo", vm)
            Chip(Icons.Rounded.NotificationsOff, "Office group mute karo", vm)
            Chip(Icons.AutoMirrored.Rounded.Chat, "Mummy ko message bhejo", vm)
        }
        Spacer(Modifier.height(10.dp))
        Glass(Modifier.fillMaxWidth().padding(bottom = 4.dp), 32.dp, solid = true) {
            Row(Modifier.padding(4.dp), verticalAlignment = Alignment.CenterVertically) {
                TextField(typed, { typed = it }, Modifier.weight(1f), singleLine = true,
                    placeholder = { Text(if (vm.orb == Orb.LISTENING) "Listening…" else "Message Droidrun") },
                    colors = TextFieldDefaults.colors(
                        focusedContainerColor = Color.Transparent, unfocusedContainerColor = Color.Transparent,
                        focusedIndicatorColor = Color.Transparent, unfocusedIndicatorColor = Color.Transparent))
                FilledIconButton({ if (typed.isBlank()) speak() else { vm.send(typed); typed = "" } },
                    Modifier.size(48.dp), enabled = !thinking) {
                    Icon(if (typed.isNotBlank()) Icons.AutoMirrored.Rounded.Send
                        else if (vm.orb == Orb.LISTENING) Icons.Rounded.GraphicEq else Icons.Rounded.Mic,
                        if (typed.isBlank()) "Speak" else "Send")
                }
            }
        }
    }
}

@Composable
fun Bubble(msg: Msg) {
    Column(Modifier.fillMaxWidth(), horizontalAlignment = if (msg.mine) Alignment.End else Alignment.Start) {
        if (msg.mine) {
            Text(msg.text, Modifier.widthIn(max = 280.dp).clip(RoundedCornerShape(20.dp, 20.dp, 4.dp, 20.dp))
                .background(Gradient).padding(16.dp, 11.dp), color = Color.White)
        } else {
            Text("Droidrun", Modifier.padding(start = 6.dp, bottom = 6.dp), style = MaterialTheme.typography.labelMedium, color = MaterialTheme.colorScheme.primary)
            Glass(Modifier.widthIn(max = 300.dp), 20.dp) { Text(msg.text, Modifier.padding(16.dp, 11.dp)) }
        }
    }
}

/** A brain inside a spinning ring. */
@Composable
fun Thinking() {
    Glass(radius = 28.dp) {
        Row(Modifier.padding(10.dp, 8.dp), verticalAlignment = Alignment.CenterVertically) {
            Box(contentAlignment = Alignment.Center) {
                CircularProgressIndicator(Modifier.size(34.dp), strokeWidth = 2.dp)
                Icon(Icons.Rounded.Psychology, null, Modifier.size(22.dp))
            }
            Text("  Droidrun is thinking…  ")
        }
    }
}
