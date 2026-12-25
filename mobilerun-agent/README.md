# Mobilerun Voice Agent (`Phone OS for Voice`)

Hands-free, cross-app Android Voice OS powered by **Mobilerun** (`mobilerun`, `mobilerun-agents`, `mobilerun-portal`) and **Gemini API**.

For the full system design, voice stack details, and roadmap, see [ARCHITECTURE_AND_PLAN.md](./ARCHITECTURE_AND_PLAN.md).

---

## 1. Prerequisites

* **Python 3.11–3.13** (Python 3.14 is not supported by `mobilerun` — use `uv` below to pin 3.12)
* **`uv`** (`pip install uv` or winget)
* **Android Debug Bridge (`adb`)** installed and in `PATH`
* **Android Phone** (Android 11+) with **Developer Options** enabled

---

## 2. Virtual Environment (`.venv`) & Dependencies

Run inside `mobilerun-agent/`:

```powershell
# Create Python 3.12 virtual environment
uv venv --python 3.12 .venv

# Activate the virtual environment (PowerShell)
.venv\Scripts\Activate.ps1

# Install Mobilerun, Voice, and Gemini dependencies
uv pip install --python .venv\Scripts\python.exe mobilerun mobilerun-agents google-genai sounddevice numpy websockets python-dotenv
```

> **Windows Note (Username with Spaces):**  
> If your Windows user path has a space (e.g., `C:\Users\pravin sharma\...`), `async_adbutils` v0.1.1 may fail on `create_subprocess_shell(" ".join(command))`. Update `.venv\Lib\site-packages\async_adbutils\_utils.py` inside `async_run` to use:
> ```python
> process = await asyncio.create_subprocess_exec(*command)
> ```

---

## 3. Connect Android Device via ADB

### Option A: USB Debugging (Recommended for initial setup)
1. Enable **USB debugging** in **Settings → Developer options**.
2. Connect the phone via USB and accept the **Allow USB debugging** prompt.
3. Verify:
   ```powershell
   adb devices -l
   ```

### Option B: Wireless Debugging (Same Wi-Fi Network)
1. Enable **USB debugging** and **Wireless debugging** in **Developer options**.
2. Tap **Pair device with pairing code** to get `<IP>:<PAIR_PORT>` and the 6-digit code.
3. Run:
   ```powershell
   adb pair <IP>:<PAIR_PORT> <PAIRING_CODE>
   adb connect <IP>:<MAIN_PORT>
   adb devices -l
   ```

---

## 4. Install & Setup Mobilerun Portal APK

Once `adb devices -l` shows your device (e.g., `RZCW91KZ51N`):

```powershell
# 1. Download the latest Mobilerun Portal APK from GitHub Releases
$rel = Invoke-RestMethod "https://api.github.com/repos/droidrun/mobilerun-portal/releases/latest"
$apk = $rel.assets | Where-Object { $_.name -like "*.apk" } | Select-Object -First 1
Invoke-WebRequest -Uri $apk.browser_download_url -OutFile "mobilerun-portal.apk"

# 2. Install onto the connected phone (replace <SERIAL> if multiple devices)
adb install -r "mobilerun-portal.apk"

# 3. Forward Portal HTTP (8080) and WebSocket (8081) ports
adb forward tcp:8080 tcp:8080
adb forward tcp:8081 tcp:8081

# 4. Launch Mobilerun Portal on the phone
adb shell monkey -p com.mobilerun.portal -c android.intent.category.LAUNCHER 1
```

### Grant Required Permissions on Phone
1. Enable **Accessibility Service** for **Mobilerun Portal** *(on Android 14+, if "Restricted setting" appears: App Info → ⋮ → **Allow restricted settings**, then enable Accessibility)*.
2. Enable **Notification Access** (for WebSocket notification streaming).
3. Turn ON the **Local HTTP / WebSocket Server** toggle and copy the auth token.

### Verify Portal Connectivity
```powershell
.venv\Scripts\mobilerun.exe device ping -d <SERIAL>
# Expected: ✓ <SERIAL>: Portal is accessible.
```

---

## 5. Environment Configuration (`.env`)

Copy `.env.example` to `.env` and fill in your credentials:

```powershell
Copy-Item .env.example .env
```

```env
GEMINI_API_KEY=your_paid_gemini_api_key_here
PORTAL_AUTH_TOKEN=your_portal_auth_token_here
ADB_DEVICE=RZCW91KZ51N
```

---

## 6. Agent Dry Run

Load `.env` into your PowerShell session and run a quick dry-run test using [config.yaml](./config.yaml):

```powershell
# Load .env variables into current PowerShell session
Get-Content .env | ForEach-Object {
    if ($_ -match '^\s*([^#=]+?)\s*=\s*(.+?)\s*$') {
        [Environment]::SetEnvironmentVariable($matches[1], $matches[2], 'Process')
    }
}
$env:GOOGLE_API_KEY = $env:GEMINI_API_KEY

# Run dry-run task
.venv\Scripts\mobilerun.exe agent run "Open Settings" --agent-config config.yaml -d $env:ADB_DEVICE -y --steps 8 --vision on
```
