# VISION Android App (Samsung S23 Ultra)

This native Kotlin + Jetpack Compose app adds:
- Real-time **Android 12+ `RenderEffect` / BlurBehind** floating Tony Stark HUD overlay over any app (`StarkHudOverlay.kt`).
- Persistent foreground microphone service (`VisionVoiceService.kt`) connected to your **24/7 Cloud Brain** so it works even when your laptop is shut down.
- Maximum accessibility setup buttons (Overlay, Accessibility Service, All Files Access, Samsung One UI Never-Sleeping battery exemption).

## Build the `.apk` with **0 GB** Android SDK on your laptop (Free Cloud Build)
1. Push this repo (or just `mobile_android/`) to a **private GitHub repository**.
2. Open the **Actions** tab → select **Build VISION S23 Ultra APK** → click **Run workflow**.
3. Download `VISION-S23Ultra-debug-apk.zip`, unzip it, and install `app-debug.apk` on your Samsung S23 Ultra.
4. Open **VISION**, paste your 24/7 Cloud Run Brain URL + auth token, and tap the 4 one-time permission buttons.

> **Instant Alternative (no APK needed today):** Open your Brain URL directly in Chrome on your Samsung S23 Ultra and tap **Menu → Add to Home screen** to use the frosted-glass **VISION Web HUD PWA** right away.
