package com.vision.companion.service

import android.accessibilityservice.AccessibilityService
import android.view.accessibility.AccessibilityEvent

/**
 * Accessibility bridge enabling VISION to assist with apps and screen context on S23 Ultra.
 * Users can leave banking/password apps excluded for safety.
 */
class VisionAccessibilityService : AccessibilityService() {

    override fun onAccessibilityEvent(event: AccessibilityEvent?) {
        // Extend with notification summaries & voice-triggered UI actions
    }

    override fun onInterrupt() {
        // No-op
    }
}
