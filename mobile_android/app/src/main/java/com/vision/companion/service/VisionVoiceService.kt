package com.vision.companion.service

import android.app.Notification
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.Service
import android.content.Context
import android.content.Intent
import android.os.Build
import android.os.IBinder
import androidx.core.app.NotificationCompat
import com.vision.companion.overlay.StarkHudOverlay
import okhttp3.OkHttpClient
import okhttp3.Request
import okhttp3.Response
import okhttp3.WebSocket
import okhttp3.WebSocketListener
import org.json.JSONObject

/**
 * Persistent foreground service keeping Samsung S23 Ultra linked to VISION's 24/7 Cloud Brain.
 */
class VisionVoiceService : Service() {

    private lateinit var overlay: StarkHudOverlay
    private val client = OkHttpClient()
    private var ws: WebSocket? = null

    override fun onCreate() {
        super.onCreate()
        overlay = StarkHudOverlay(this)
        createNotificationChannel()
        startForeground(101, buildNotification("VISION standby — linked to 24/7 Brain."))
        connectBrainWebSocket()
    }

    private fun connectBrainWebSocket() {
        val prefs = getSharedPreferences("vision_prefs", Context.MODE_PRIVATE)
        val rawUrl = prefs.getString("brain_url", "")?.trim().orEmpty()
        val token = prefs.getString("auth_token", "")?.trim().orEmpty()
        if (rawUrl.isEmpty() || rawUrl.contains("your-vision-brain")) return

        val wsBase = rawUrl
            .removeSuffix("/")
            .replace("https://", "wss://")
            .replace("http://", "ws://")
        val target = if (token.isNotEmpty()) "$wsBase/ws/client?token=$token" else "$wsBase/ws/client"

        val request = Request.Builder().url(target).build()
        ws = client.newWebSocket(request, object : WebSocketListener() {
            override fun onMessage(webSocket: WebSocket, text: String) {
                try {
                    val json = JSONObject(text)
                    val type = json.optString("type")
                    if (type == "hud_state" || type == "reply") {
                        val state = json.optString("state", "speaking")
                        val caption = json.optString("text", "")
                        if (caption.isNotEmpty()) {
                            overlay.show(state = state, caption = caption)
                        }
                    }
                } catch (_: Exception) {
                }
            }
        })
    }

    private fun createNotificationChannel() {
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) {
            val ch = NotificationChannel(
                "vision_channel",
                "VISION Personal Companion",
                NotificationManager.IMPORTANCE_LOW
            )
            val nm = getSystemService(NotificationManager::class.java)
            nm.createNotificationChannel(ch)
        }
    }

    private fun buildNotification(text: String): Notification {
        return NotificationCompat.Builder(this, "vision_channel")
            .setContentTitle("VISION Active")
            .setContentText(text)
            .setSmallIcon(android.R.drawable.ic_btn_speak_now)
            .setOngoing(true)
            .build()
    }

    override fun onStartCommand(intent: Intent?, flags: Int, startId: Int): Int {
        return START_STICKY
    }

    override fun onDestroy() {
        ws?.close(1000, "Service stopped")
        overlay.dismiss()
        super.onDestroy()
    }

    override fun onBind(intent: Intent?): IBinder? = null
}
