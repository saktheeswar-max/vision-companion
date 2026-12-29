# VISION — Personal Companion (Mark VIII)

A Tony Stark–style personal AI companion stored entirely on **Drive `D:` (`D:\Vision-personal companion`)** for your **Windows laptop** and **Samsung S23 Ultra** — engineered to stay reachable from your phone **even when your laptop is shut down**.

## Architecture
- **`brain/` — 24/7 Central Brain (FastAPI + WebSocket + Gemini + Memory + 5TB Drive)**
  - Runs locally on your laptop today **and** deploys to Google Cloud Run via `brain/Dockerfile` so your Samsung S23 Ultra works 24/7 even with your laptop off.
  - Long-term SQLite + FTS5 + vector cosine memory (`brain/memory/store.py`) storing conversations, personal facts, reminders, and indexed project chunks.
  - 5TB Google Drive vault connector (`brain/memory/drive_sync.py`) creating `VISION_Vault/{Projects, Backups, Notes, VoiceLogs}`.
- **`brain/web_hud/` — Frosted-Glass Stark Web HUD PWA**
  - Instant mobile UI for your Samsung S23 Ultra Chrome (**Menu → Add to Home screen**) with animated audio-reactive glowing core, voice input/output, and memory drawer.
- **`laptop_agent/` — Windows Agent + Voice-Only Lock + Native Blurred Stark HUD**
  - Frameless, always-on-top **Windows Acrylic-blurred HUD** (`laptop_agent/hud/stark_hud.py`) that pulses to VISION's voice and fades out when idle.
  - **Voiceprint Lock** (`laptop_agent/voice/speaker_verify.py` + `enroll_voice.py`): enrolls your voice in ~25 seconds so VISION wakes **only for your voice**.
  - Remote laptop tools (`pc_control.py`, `project_indexer.py`) bridged over `/ws/node/laptop` with safety confirmation for shell commands.
- **`mobile_android/` — Native Samsung S23 Ultra Kotlin App**
  - `SYSTEM_ALERT_WINDOW` + Android 12+ `BlurBehind` floating Stark HUD overlay over any app, foreground service, Accessibility Service, and All Files Access.
  - Includes `.github/workflows/build-apk.yml` so you can build the `.apk` free in the cloud (0 GB Android SDK on Drive `D:`).

---

## Quick Start

### 1. Add your Gemini API Key (starts free)
Edit `D:\Vision-personal companion\.env` (copy from `.env.example` if needed) and set:
```env
GEMINI_API_KEY=your_key_from_aistudio_google_com
VISION_AUTH_TOKEN=your_strong_secret
INDEXED_PROJECT_DIRS=D:\YourProject1,D:\YourProject2
```
*(Even without `GEMINI_API_KEY`, VISION's local memory/command router, Stark HUD, and Web PWA work right away.)*

### 2. Enroll Your Voice ("Only My Voice" Lock) — ~25 seconds
```powershell
& "D:\Vision-personal companion\.venv\Scripts\python.exe" -m laptop_agent.voice.enroll_voice
```

### 3. Preview the Tony Stark Acrylic-Blurred HUD
```powershell
& "D:\Vision-personal companion\.venv\Scripts\python.exe" -m laptop_agent.hud.stark_hud --demo
```

### 4. Launch VISION (Brain + Laptop Agent + HUD)
```powershell
& "D:\Vision-personal companion\start_vision.ps1"
```
- Open **http://127.0.0.1:8765** to try the **Stark Web HUD PWA**.
- Look for the glowing VISION icon in your Windows system tray.

### 5. Connect Your 5TB Google Drive Vault (Optional)
1. In Google Cloud Console, enable **Google Drive API**.
2. Create an **OAuth 2.0 Desktop App** client and download the JSON to:
   `D:\Vision-personal companion\data\google_credentials.json`
3. Trigger a one-time authentication:
```powershell
& "D:\Vision-personal companion\.venv\Scripts\python.exe" -c "from brain.config import get_settings; from brain.memory.drive_sync import GoogleDriveVault; s=get_settings(); GoogleDriveVault(s.google_drive_credentials_file, s.google_drive_token_file, s.google_drive_vault_name).authenticate()"
```
VISION will automatically create `VISION_Vault` (`Projects`, `Backups`, `Notes`, `VoiceLogs`) in your 5TB Drive.

### 6. Use VISION on Your Samsung S23 Ultra (Even When Laptop Is Shut Down)
1. Deploy the Brain 24/7 to Google Cloud Run (free tier eligible):
   ```powershell
   & "D:\Vision-personal companion\scripts\deploy_cloud_run.ps1" -ProjectId YOUR_GCP_PROJECT_ID
   ```
   *(Set `GEMINI_API_KEY` and `VISION_AUTH_TOKEN` as Cloud Run environment variables in the Cloud Console.)*
2. Update `BRAIN_URL` in your laptop `.env` to the Cloud Run HTTPS URL so your laptop and phone share the same Brain.
3. **Option A (Instant):** Open the Cloud Run HTTPS URL in Chrome on your Samsung S23 Ultra → **Add to Home screen**.
4. **Option B (Native Overlay APK):** Follow [`mobile_android/README.md`](mobile_android/README.md) to build `app-debug.apk` in the cloud via GitHub Actions and sideload it on your S23 Ultra.

---

## Run Verification Tests
```powershell
& "D:\Vision-personal companion\.venv\Scripts\python.exe" -m pytest "D:\Vision-personal companion\tests\test_vision_core.py" -v
```
