package com.vision.companion.service

import android.app.Notification
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.Service
import android.content.Context
import android.content.Intent
import android.content.pm.PackageManager
import android.net.Uri
import android.os.Build
import android.os.IBinder
import android.provider.AlarmClock
import androidx.core.app.NotificationCompat
import androidx.core.content.ContextCompat
import com.vision.companion.overlay.StarkHudOverlay
import okhttp3.OkHttpClient
import okhttp3.Request
import okhttp3.WebSocket
import okhttp3.WebSocketListener
import org.json.JSONArray
import org.json.JSONObject

/**
 * Persistent foreground service keeping Samsung S23 Ultra linked to VISION's 24/7 Cloud Brain
 * for both floating blurred HUD overlays AND remote phone actions (/ws/node/phone).
 */
class VisionVoiceService : Service() {

    private lateinit var overlay: StarkHudOverlay
    private val client = OkHttpClient()
    private var clientWs: WebSocket? = null
    private var nodeWs: WebSocket? = null

    override fun onCreate() {
        super.onCreate()
        overlay = StarkHudOverlay(this)
        createNotificationChannel()
        startForeground(101, buildNotification("VISION standby — linked to 24/7 Brain."))
        connectBrainWebSockets()
    }

    private fun connectBrainWebSockets() {
        val prefs = getSharedPreferences("vision_prefs", Context.MODE_PRIVATE)
        val rawUrl = prefs.getString("brain_url", "")?.trim().orEmpty()
        val token = prefs.getString("auth_token", "")?.trim().orEmpty()
        if (rawUrl.isEmpty() || rawUrl.contains("your-vision-brain")) return

        val wsBase = rawUrl
            .removeSuffix("/")
            .replace("https://", "wss://")
            .replace("http://", "ws://")
        val qs = if (token.isNotEmpty()) "?token=$token" else ""

        // 1. HUD display stream
        clientWs = client.newWebSocket(
            Request.Builder().url("$wsBase/ws/client$qs").build(),
            object : WebSocketListener() {
                override fun onMessage(webSocket: WebSocket, text: String) {
                    try {
                        val json = JSONObject(text)
                        val type = json.optString("type")
                        if (type == "hud_state" || type == "reply_text" || type == "reply") {
                            val state = json.optString("state", "speaking")
                            val caption = json.optString("text", "")
                            if (caption.isNotEmpty()) {
                                overlay.show(state = state, caption = caption)
                            }
                        }
                    } catch (_: Exception) {
                    }
                }
            }
        )

        // 2. Remote phone action bridge (/ws/node/phone)
        nodeWs = client.newWebSocket(
            Request.Builder().url("$wsBase/ws/node/phone$qs").build(),
            object : WebSocketListener() {
                override fun onOpen(webSocket: WebSocket, response: okhttp3.Response) {
                    val caps = JSONArray(listOf("call_phone", "open_app", "open_whatsapp", "set_alarm", "tap_text"))
                    val hello = JSONObject()
                        .put("type", "hello")
                        .put("capabilities", caps)
                    webSocket.send(hello.toString())
                }

                override fun onMessage(webSocket: WebSocket, text: String) {
                    try {
                        val json = JSONObject(text)
                        if (json.optString("type") != "command") return
                        val reqId = json.optString("request_id")
                        val action = json.optString("action")
                        val params = json.optJSONObject("params") ?: JSONObject()
                        val result = handlePhoneCommand(action, params)
                        val resp = JSONObject()
                            .put("type", "command_result")
                            .put("request_id", reqId)
                            .put("result", result)
                        webSocket.send(resp.toString())
                    } catch (_: Exception) {
                    }
                }
            }
        )
    }

    private fun handlePhoneCommand(action: String, params: JSONObject): JSONObject {
        return try {
            when (action) {
                "call_phone" -> {
                    val number = params.optString("number").trim()
                    val hasPerm = ContextCompat.checkSelfPermission(
                        this,
                        android.Manifest.permission.CALL_PHONE
                    ) == PackageManager.PERMISSION_GRANTED
                    val intentAction = if (hasPerm) Intent.ACTION_CALL else Intent.ACTION_DIAL
                    val intent = Intent(intentAction, Uri.parse("tel:$number")).apply {
                        addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
                    }
                    startActivity(intent)
                    JSONObject().put("ok", true).put("message", if (hasPerm) "Calling $number." else "Dialer opened for $number.")
                }

                "open_whatsapp" -> {
                    val href = params.optString("href").trim().ifEmpty {
                        "https://wa.me/${params.optString("number")}"
                    }
                    val intent = Intent(Intent.ACTION_VIEW, Uri.parse(href)).apply {
                        addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
                    }
                    startActivity(intent)
                    JSONObject().put("ok", true).put("message", "Opened WhatsApp.")
                }

                "open_app" -> {
                    val appName = params.optString("app_name").trim().lowercase()
                    val pm = packageManager
                    val apps = pm.getInstalledApplications(0)
                    val match = apps.firstOrNull {
                        pm.getApplicationLabel(it).toString().lowercase().contains(appName)
                    }
                    if (match != null) {
                        val launch = pm.getLaunchIntentForPackage(match.packageName)
                        if (launch != null) {
                            launch.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
                            startActivity(launch)
                            JSONObject().put("ok", true).put("message", "Launched $appName.")
                        } else {
                            JSONObject().put("ok", false).put("message", "Cannot launch $appName.")
                        }
                    } else {
                        JSONObject().put("ok", false).put("message", "App '$appName' not found.")
                    }
                }

                "set_alarm" -> {
                    val hour = params.optInt("hour", 7)
                    val minute = params.optInt("minute", 0)
                    val msg = params.optString("message", "VISION Alarm")
                    val intent = Intent(AlarmClock.ACTION_SET_ALARM).apply {
                        putExtra(AlarmClock.EXTRA_HOUR, hour)
                        putExtra(AlarmClock.EXTRA_MINUTES, minute)
                        putExtra(AlarmClock.EXTRA_MESSAGE, msg)
                        addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
                    }
                    startActivity(intent)
                    JSONObject().put("ok", true).put("message", "Alarm set for $hour:${"%02d".format(minute)}.")
                }

                "tap_text" -> {
                    val label = params.optString("label")
                    val svc = VisionAccessibilityService.instance
                    if (svc != null && svc.tapNodeByText(label)) {
                        JSONObject().put("ok", true).put("message", "Tapped '$label'.")
                    } else {
                        JSONObject().put("ok", false).put("message", "Could not tap '$label'. Enable Accessibility Service.")
                    }
                }

                else -> JSONObject().put("ok", false).put("message", "Unknown phone action: $action")
            }
        } catch (e: Exception) {
            JSONObject().put("ok", false).put("message", "Phone action failed: ${e.message}")
        }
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

    override fun onStartCommand(intent: Intent?, flags: Int, startId: Int): Int = START_STICKY

    override fun onDestroy() {
        clientWs?.close(1000, "Service stopped")
        nodeWs?.close(1000, "Service stopped")
        overlay.dismiss()
        super.onDestroy()
    }

    override fun onBind(intent: Intent?): IBinder? = null
}
