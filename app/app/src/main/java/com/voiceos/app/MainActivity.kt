package com.voiceos.app

import android.Manifest
import android.graphics.Color as AColor
import android.os.Bundle
import androidx.activity.*
import androidx.activity.compose.*
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.animation.Crossfade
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
import androidx.compose.ui.graphics.vector.ImageVector
import androidx.compose.ui.platform.LocalDensity
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.input.PasswordVisualTransformation
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.unit.*
import androidx.lifecycle.viewmodel.compose.viewModel

private val Violet = Color(0xFF7C5CFF)
private val Cyan = Color(0xFF22D3EE)
private val Pink = Color(0xFFFF6FB5)
private val Accent = Brush.linearGradient(listOf(Violet, Cyan))

class MainActivity : ComponentActivity() {
    override fun onStart() {
        super.onStart()
        startForegroundService(android.content.Intent(this, DeviceService::class.java))
        stopService(android.content.Intent(this, BubbleService::class.java))
    }

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        setContent {
            val vm: MainViewModel = viewModel()
            SideEffect {
                val bars = if (vm.dark) SystemBarStyle.dark(AColor.TRANSPARENT)
                else SystemBarStyle.light(AColor.TRANSPARENT, AColor.TRANSPARENT)
                enableEdgeToEdge(bars, bars)
            }
            VoiceTheme(vm.dark) { App(vm) }
        }
    }
}

/** Frosted-glass look: translucent fill with a light-catching border. */
@Composable
fun Glass(modifier: Modifier = Modifier, radius: Dp = 24.dp, solid: Boolean = false, content: @Composable () -> Unit) {
    val dark = MaterialTheme.colorScheme.background.red < 0.5f
    Surface(
        modifier = modifier,
        shape = RoundedCornerShape(radius),
        color = if (solid) MaterialTheme.colorScheme.surface.copy(alpha = 0.96f)
            else Color.White.copy(alpha = if (dark) 0.08f else 0.55f),
        shadowElevation = if (solid) 10.dp else 0.dp,
        contentColor = MaterialTheme.colorScheme.onBackground,
        border = BorderStroke(if (solid) 1.5.dp else 1.dp, Brush.linearGradient(
            if (solid) listOf(Violet.copy(alpha = 0.8f), Cyan.copy(alpha = 0.6f))
            else listOf(Color.White.copy(alpha = if (dark) 0.35f else 0.95f), Color.White.copy(alpha = 0.06f)))),
        content = content,
    )
}

@Composable
fun App(vm: MainViewModel) {
    var tab by remember { mutableIntStateOf(0) }
    val background = MaterialTheme.colorScheme.background
    Box(Modifier.fillMaxSize().backdrop(background)) {
        Scaffold(
            containerColor = Color.Transparent,
            contentColor = MaterialTheme.colorScheme.onBackground,
            topBar = {
                Row(Modifier.statusBarsPadding().padding(20.dp, 8.dp), verticalAlignment = Alignment.CenterVertically) {
                    Column(Modifier.weight(1f)) {
                        Text("Voice OS", style = MaterialTheme.typography.headlineMedium, fontWeight = FontWeight.Bold)
                        Text("Your phone, hands-free", style = MaterialTheme.typography.bodySmall)
                    }
                    val context = androidx.compose.ui.platform.LocalContext.current
                    Glass(radius = 50.dp) {
                        IconButton({ minimize(context as ComponentActivity) }) {
                            Icon(Icons.Rounded.PictureInPictureAlt, "Minimize to bubble")
                        }
                    }
                    Spacer(Modifier.width(8.dp))
                    Glass(radius = 50.dp) {
                        IconButton({ vm.toggleTheme() }) {
                            Crossfade(vm.dark, label = "theme") {
                                Icon(if (it) Icons.Rounded.LightMode else Icons.Rounded.DarkMode, "Switch theme")
                            }
                        }
                    }
                }
            },
            bottomBar = {
                if (WindowInsets.ime.getBottom(LocalDensity.current) == 0) {
                    Glass(Modifier.navigationBarsPadding().padding(16.dp, 8.dp), 32.dp, solid = true) {
                        NavigationBar(containerColor = Color.Transparent, windowInsets = WindowInsets(0)) {
                            listOf(
                                Icons.Rounded.Mic to "Voice",
                                Icons.Rounded.Notifications to "Alerts",
                                Icons.Rounded.Shield to "Vault",
                            ).forEachIndexed { i, (icon, name) ->
                                NavigationBarItem(tab == i, { tab = i }, { Icon(icon, null) }, label = { Text(name) })
                            }
                        }
                    }
                }
            },
        ) { padding ->
            Box(Modifier.padding(padding).consumeWindowInsets(padding).imePadding().padding(horizontal = 20.dp).fillMaxSize()) {
                when (tab) {
                    0 -> Home(vm)
                    1 -> Notifications(vm) { vm.send(it); tab = 0 }
                    else -> Vault(vm)
                }
            }
        }
    }
    vm.pending?.let { ConfirmSheet(vm, it) }
}

@Composable
fun Chip(icon: ImageVector, text: String, vm: MainViewModel) {
    Glass(radius = 50.dp) {
        Row(Modifier.clickable { vm.send(text) }.padding(14.dp, 10.dp), verticalAlignment = Alignment.CenterVertically) {
            Icon(icon, null, Modifier.size(18.dp), tint = MaterialTheme.colorScheme.primary)
            Spacer(Modifier.width(6.dp))
            Text(text, style = MaterialTheme.typography.labelLarge)
        }
    }
}

@OptIn(ExperimentalMaterial3Api::class)
@Composable
fun ConfirmSheet(vm: MainViewModel, reply: Reply) {
    ModalBottomSheet(onDismissRequest = { vm.cancel() }, containerColor = MaterialTheme.colorScheme.surface) {
        Column(Modifier.padding(24.dp), Arrangement.spacedBy(12.dp)) {
            Icon(if (reply.is_payment) Icons.Rounded.Warning else Icons.Rounded.VerifiedUser, null,
                Modifier.size(40.dp).align(Alignment.CenterHorizontally),
                tint = if (reply.is_payment) Color(0xFFF59E0B) else MaterialTheme.colorScheme.primary)
            if (reply.is_payment) Text("Payment Guard: you may need to enter your UPI PIN or biometrics yourself.",
                color = Color(0xFFF59E0B))
            Text(reply.spoken_text, style = MaterialTheme.typography.titleMedium)
            LinearProgressIndicator(progress = { vm.secondsLeft / 60f }, Modifier.fillMaxWidth())
            Button({ vm.confirm() }, Modifier.fillMaxWidth().height(52.dp)) { Text("Confirm") }
            OutlinedButton({ vm.cancel() }, Modifier.fillMaxWidth().height(52.dp)) { Text("Cancel") }
        }
    }
}

@Composable
fun Notifications(vm: MainViewModel, reply: (String) -> Unit) {
    var target by remember { mutableStateOf<String?>(null) }
    var text by remember { mutableStateOf("") }
    if (vm.notifications.isEmpty()) Column(Modifier.fillMaxSize(), Arrangement.Center, Alignment.CenterHorizontally) {
        Icon(Icons.Rounded.NotificationsNone, null, Modifier.size(64.dp), tint = MaterialTheme.colorScheme.primary)
        Text("You're all caught up", style = MaterialTheme.typography.titleMedium)
    }
    LazyColumn(verticalArrangement = Arrangement.spacedBy(10.dp)) {
        items(vm.notifications) { brief ->
            Glass(Modifier.fillMaxWidth()) {
                Column(Modifier.padding(18.dp)) {
                    Text(brief)
                    TextButton({ target = brief; text = "" }) {
                        Icon(Icons.AutoMirrored.Rounded.Reply, null)
                        Text(" Reply")
                    }
                }
            }
        }
    }
    target?.let { brief ->
        AlertDialog(
            onDismissRequest = { target = null },
            title = { Text("Your reply") },
            text = { OutlinedTextField(text, { text = it }) },
            confirmButton = { TextButton({ target = null; reply("Reply to this notification: $brief. Say: $text") },
                enabled = text.isNotBlank()) { Text("Send") } },
        )
    }
}

@Composable
fun Vault(vm: MainViewModel) {
    var label by remember { mutableStateOf("") }
    var secret by remember { mutableStateOf("") }
    val round = RoundedCornerShape(16.dp)
    Column(Modifier.verticalScroll(rememberScrollState()), Arrangement.spacedBy(14.dp)) {
        DeviceSetup(vm)
        Section(Icons.Rounded.Link, "Connection") {
            OutlinedTextField(vm.url, { vm.url = it }, Modifier.fillMaxWidth(), label = { Text("Server URL") }, shape = round)
            OutlinedTextField(vm.token, { vm.token = it }, Modifier.fillMaxWidth(), label = { Text("API token (optional)") },
                shape = round, visualTransformation = PasswordVisualTransformation())
            Button({ vm.saveConnection() }) { Text("Save connection") }
        }
        Section(Icons.Rounded.Lock, "Credential vault") {
            Text("Stored encrypted on this phone.", style = MaterialTheme.typography.bodySmall)
            OutlinedTextField(label, { label = it }, Modifier.fillMaxWidth(), label = { Text("App label") }, shape = round)
            OutlinedTextField(secret, { secret = it }, Modifier.fillMaxWidth(), label = { Text("Secret") },
                shape = round, visualTransformation = PasswordVisualTransformation())
            Button({ vm.saveSecret(label.trim(), secret); label = ""; secret = "" },
                enabled = label.isNotBlank() && secret.isNotEmpty()) { Text("Save") }
            vm.vaultLabels.forEach {
                Row(verticalAlignment = Alignment.CenterVertically) {
                    Text(it, Modifier.weight(1f))
                    IconButton({ vm.deleteSecret(it) }) { Icon(Icons.Rounded.Delete, "Delete $it") }
                }
            }
        }
        Spacer(Modifier.height(8.dp))
    }
}

@Composable
fun Section(icon: ImageVector, title: String, content: @Composable ColumnScope.() -> Unit) {
    Glass(Modifier.fillMaxWidth()) {
        Column(Modifier.padding(18.dp), Arrangement.spacedBy(10.dp)) {
            Row(verticalAlignment = Alignment.CenterVertically) {
                Icon(icon, null, tint = MaterialTheme.colorScheme.primary)
                Text("  $title", style = MaterialTheme.typography.titleMedium)
            }
            content()
        }
    }
}

@Composable
fun VoiceTheme(dark: Boolean, content: @Composable () -> Unit) {
    val colors = if (dark) darkColorScheme(
        primary = Color(0xFFB4A2FF), background = Color(0xFF0B0B1A), surface = Color(0xFF17172B))
    else lightColorScheme(
        primary = Color(0xFF5B3FE0), background = Color(0xFFF2F1FF), surface = Color.White)
    MaterialTheme(colorScheme = colors, content = content)
}

/** The opaque background with its colour glows, shared by both window sizes. */
fun Modifier.backdrop(base: Color) = background(base).drawBehind {
    fun glow(color: Color, x: Float, y: Float) {
        val center = androidx.compose.ui.geometry.Offset(size.width * x, size.height * y)
        val r = size.width * 0.8f
        drawCircle(Brush.radialGradient(listOf(color.copy(alpha = 0.3f), Color.Transparent), center, r), r, center)
    }
    glow(Violet, 0f, 0.15f)
    glow(Cyan, 1f, 0.55f)
    glow(Pink, 0.15f, 0.95f)
}
