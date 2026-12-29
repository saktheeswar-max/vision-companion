package com.vision.companion

import android.Manifest
import android.content.Context
import android.content.Intent
import android.net.Uri
import android.os.Build
import android.os.Bundle
import android.os.Environment
import android.provider.Settings
import androidx.activity.ComponentActivity
import androidx.activity.compose.setContent
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.background
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import com.vision.companion.overlay.StarkHudOverlay
import com.vision.companion.service.VisionVoiceService

class MainActivity : ComponentActivity() {

    private lateinit var overlay: StarkHudOverlay

    private val micPermission = registerForActivityResult(
        ActivityResultContracts.RequestMultiplePermissions()
    ) { }

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        overlay = StarkHudOverlay(this)

        val prefs = getSharedPreferences("vision_prefs", Context.MODE_PRIVATE)
        val perms = mutableListOf(Manifest.permission.RECORD_AUDIO)
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU) {
            perms.add(Manifest.permission.POST_NOTIFICATIONS)
        }
        micPermission.launch(perms.toTypedArray())

        setContent {
            var brainUrl by remember {
                mutableStateOf(prefs.getString("brain_url", "https://your-vision-brain.a.run.app") ?: "")
            }
            var authToken by remember {
                mutableStateOf(prefs.getString("auth_token", "") ?: "")
            }
            var status by remember { mutableStateOf("Ready — configure your 24/7 Cloud Run Brain URL.") }

            Surface(modifier = Modifier.fillMaxSize(), color = Color(0xFF040810)) {
                Column(
                    modifier = Modifier
                        .fillMaxSize()
                        .padding(20.dp)
                        .verticalScroll(rememberScrollState()),
                    verticalArrangement = Arrangement.spacedBy(14.dp)
                ) {
                    Text(
                        "VISION // S23 ULTRA",
                        color = Color(0xFFFFCF56),
                        fontSize = 22.sp,
                        fontWeight = FontWeight.Bold,
                        letterSpacing = 3.sp
                    )
                    Text(
                        "Works 24/7 even when your laptop is shut down.",
                        color = Color(0xFF9ACCE2),
                        fontSize = 13.sp
                    )

                    OutlinedTextField(
                        value = brainUrl,
                        onValueChange = { brainUrl = it },
                        label = { Text("24/7 Brain URL", color = Color(0xFF4BE3FF)) },
                        modifier = Modifier.fillMaxWidth()
                    )

                    OutlinedTextField(
                        value = authToken,
                        onValueChange = { authToken = it },
                        label = { Text("VISION Auth Token", color = Color(0xFF4BE3FF)) },
                        modifier = Modifier.fillMaxWidth()
                    )

                    Button(
                        onClick = {
                            prefs.edit()
                                .putString("brain_url", brainUrl.trim())
                                .putString("auth_token", authToken.trim())
                                .apply()
                            status = "Saved connection settings."
                        },
                        modifier = Modifier.fillMaxWidth()
                    ) { Text("SAVE BRAIN SETTINGS") }

                    Row(horizontalArrangement = Arrangement.spacedBy(10.dp), modifier = Modifier.fillMaxWidth()) {
                        Button(
                            onClick = {
                                if (!Settings.canDrawOverlays(this@MainActivity)) {
                                    startActivity(
                                        Intent(
                                            Settings.ACTION_MANAGE_OVERLAY_PERMISSION,
                                            Uri.parse("package:$packageName")
                                        )
                                    )
                                } else {
                                    overlay.show(
                                        state = "SPEAKING",
                                        caption = "Good evening, Sir. VISION overlay online on your S23 Ultra."
                                    )
                                    status = "Stark Blur HUD overlay shown."
                                }
                            },
                            modifier = Modifier.weight(1f)
                        ) { Text("PREVIEW HUD") }

                        Button(
                            onClick = {
                                val intent = Intent(this@MainActivity, VisionVoiceService::class.java)
                                startForegroundService(intent)
                                status = "Background voice service started."
                            },
                            modifier = Modifier.weight(1f)
                        ) { Text("START SERVICE") }
                    }

                    HorizontalDivider(color = Color(0x334BE3FF))
                    Text("MAXIMUM ACCESSIBILITY SETUP", color = Color(0xFFFFCF56), fontSize = 13.sp, letterSpacing = 1.5.sp)

                    OutlinedButton(
                        onClick = {
                            startActivity(
                                Intent(Settings.ACTION_MANAGE_OVERLAY_PERMISSION, Uri.parse("package:$packageName"))
                            )
                        },
                        modifier = Modifier.fillMaxWidth()
                    ) { Text("1. Grant Floating HUD Overlay Permission") }

                    OutlinedButton(
                        onClick = { startActivity(Intent(Settings.ACTION_ACCESSIBILITY_SETTINGS)) },
                        modifier = Modifier.fillMaxWidth()
                    ) { Text("2. Enable VISION Accessibility Service") }

                    OutlinedButton(
                        onClick = {
                            if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.R && !Environment.isExternalStorageManager()) {
                                startActivity(
                                    Intent(
                                        Settings.ACTION_MANAGE_APP_ALL_FILES_ACCESS_PERMISSION,
                                        Uri.parse("package:$packageName")
                                    )
                                )
                            } else {
                                status = "All Files Access already granted."
                            }
                        },
                        modifier = Modifier.fillMaxWidth()
                    ) { Text("3. Grant All Files Access") }

                    OutlinedButton(
                        onClick = {
                            startActivity(
                                Intent(
                                    Settings.ACTION_REQUEST_IGNORE_BATTERY_OPTIMIZATIONS,
                                    Uri.parse("package:$packageName")
                                )
                            )
                        },
                        modifier = Modifier.fillMaxWidth()
                    ) { Text("4. Disable Battery Sleep (One UI Never-Sleeping)") }

                    Box(
                        modifier = Modifier
                            .fillMaxWidth()
                            .background(Color(0x660A1626), RoundedCornerShape(12.dp))
                            .padding(12.dp)
                    ) {
                        Text(status, color = Color(0xFFE6F6FF), fontSize = 12.sp)
                    }
                }
            }
        }
    }

    override fun onDestroy() {
        overlay.dismiss()
        super.onDestroy()
    }
}
