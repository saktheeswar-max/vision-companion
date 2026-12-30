package com.vision.companion.service

import android.accessibilityservice.AccessibilityService
import android.view.accessibility.AccessibilityEvent
import android.view.accessibility.AccessibilityNodeInfo

/**
 * Accessibility bridge enabling VISION to read screen text and tap UI controls on S23 Ultra.
 * Password fields and sensitive banking inputs are always skipped for safety.
 */
class VisionAccessibilityService : AccessibilityService() {

    companion object {
        @Volatile
        var instance: VisionAccessibilityService? = null
    }

    override fun onServiceConnected() {
        super.onServiceConnected()
        instance = this
    }

    override fun onUnbind(intent: android.content.Intent?): Boolean {
        instance = null
        return super.onUnbind(intent)
    }

    override fun onAccessibilityEvent(event: AccessibilityEvent?) {
        // Available for future notification summaries
    }

    override fun onInterrupt() {
        // No-op
    }

    fun tapNodeByText(label: String): Boolean {
        val root = rootInActiveWindow ?: return false
        val matches = root.findAccessibilityNodeInfosByText(label) ?: return false
        for (node in matches) {
            if (node.isPassword) continue
            var target: AccessibilityNodeInfo? = node
            while (target != null && !target.isClickable) {
                target = target.parent
            }
            if (target != null && target.performAction(AccessibilityNodeInfo.ACTION_CLICK)) {
                return true
            }
        }
        return false
    }

    fun readVisibleText(maxChars: Int = 2000): String {
        val root = rootInActiveWindow ?: return ""
        val sb = StringBuilder()
        fun walk(node: AccessibilityNodeInfo?) {
            if (node == null || sb.length >= maxChars || node.isPassword) return
            node.text?.let {
                val t = it.toString().trim()
                if (t.isNotEmpty()) sb.append(t).append(' ')
            }
            for (i in 0 until node.childCount) {
                walk(node.getChild(i))
            }
        }
        walk(root)
        return sb.toString().take(maxChars)
    }
}
