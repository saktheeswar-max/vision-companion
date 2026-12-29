package com.vision.companion.overlay

import android.content.Context
import android.graphics.Canvas
import android.graphics.Color
import android.graphics.Paint
import android.graphics.PixelFormat
import android.graphics.RenderEffect
import android.graphics.Shader
import android.graphics.drawable.GradientDrawable
import android.os.Build
import android.os.Handler
import android.os.Looper
import android.view.Gravity
import android.view.View
import android.view.WindowManager
import android.widget.LinearLayout
import android.widget.TextView
import kotlin.math.cos
import kotlin.math.sin

/**
 * Floating Tony Stark / VISION system overlay with Android 12+ hardware RenderEffect blur.
 */
class StarkHudOverlay(private val context: Context) {

    private val wm = context.getSystemService(Context.WINDOW_SERVICE) as WindowManager
    private val mainHandler = Handler(Looper.getMainLooper())
    private var rootView: View? = null
    private var stateView: TextView? = null
    private var captionView: TextView? = null
    private var coreView: StarkCoreView? = null

    fun show(state: String = "SPEAKING", caption: String = "VISION online.") {
        mainHandler.post {
            if (rootView != null) {
                stateView?.text = "VISION // ${state.uppercase()}"
                captionView?.text = caption
                return@post
            }

            val container = LinearLayout(context).apply {
                orientation = LinearLayout.VERTICAL
                gravity = Gravity.CENTER_HORIZONTAL
                setPadding(48, 36, 48, 36)
                background = GradientDrawable().apply {
                    cornerRadius = 48f
                    setColor(Color.argb(200, 8, 18, 34))
                    setStroke(3, Color.argb(150, 75, 227, 255))
                }
                if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.S) {
                    setRenderEffect(null) // Backdrop blur applied via window flag below
                }
            }

            val title = TextView(context).apply {
                text = "VISION // ${state.uppercase()}"
                setTextColor(Color.rgb(255, 207, 86))
                textSize = 12f
                letterSpacing = 0.22f
                gravity = Gravity.CENTER
            }

            val core = StarkCoreView(context).apply {
                layoutParams = LinearLayout.LayoutParams(260, 260).apply {
                    topMargin = 16
                    bottomMargin = 16
                }
            }

            val cap = TextView(context).apply {
                text = caption
                setTextColor(Color.rgb(230, 246, 255))
                textSize = 14f
                gravity = Gravity.CENTER
            }

            container.addView(title)
            container.addView(core)
            container.addView(cap)
            container.setOnClickListener { dismiss() }

            val params = WindowManager.LayoutParams(
                WindowManager.LayoutParams.MATCH_PARENT,
                WindowManager.LayoutParams.WRAP_CONTENT,
                WindowManager.LayoutParams.TYPE_APPLICATION_OVERLAY,
                WindowManager.LayoutParams.FLAG_NOT_FOCUSABLE or
                    WindowManager.LayoutParams.FLAG_LAYOUT_IN_SCREEN or
                    WindowManager.LayoutParams.FLAG_BLUR_BEHIND,
                PixelFormat.TRANSLUCENT
            ).apply {
                gravity = Gravity.CENTER_VERTICAL
                if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.S) {
                    blurBehindRadius = 42
                }
            }

            wm.addView(container, params)
            rootView = container
            stateView = title
            captionView = cap
            coreView = core
            core.start()
        }
    }

    fun dismiss() {
        mainHandler.post {
            coreView?.stop()
            rootView?.let {
                try {
                    wm.removeView(it)
                } catch (_: Exception) {
                }
            }
            rootView = null
            stateView = null
            captionView = null
            coreView = null
        }
    }

    private class StarkCoreView(context: Context) : View(context) {
        private var angle = 0f
        private var running = false
        private val cyanPaint = Paint(Paint.ANTI_ALIAS_FLAG).apply {
            style = Paint.Style.STROKE
            strokeWidth = 6f
            color = Color.argb(200, 75, 227, 255)
        }
        private val goldPaint = Paint(Paint.ANTI_ALIAS_FLAG).apply {
            style = Paint.Style.STROKE
            strokeWidth = 7f
            color = Color.argb(230, 255, 207, 86)
        }
        private val corePaint = Paint(Paint.ANTI_ALIAS_FLAG).apply {
            style = Paint.Style.FILL
            color = Color.argb(240, 255, 214, 102)
        }

        private val ticker = object : Runnable {
            override fun run() {
                if (!running) return
                angle += 2.6f
                invalidate()
                postOnAnimation(this)
            }
        }

        fun start() {
            if (!running) {
                running = true
                postOnAnimation(ticker)
            }
        }

        fun stop() {
            running = false
            removeCallbacks(ticker)
        }

        override fun onDraw(canvas: Canvas) {
            super.onDraw(canvas)
            val cx = width / 2f
            val cy = height / 2f
            val pulse = 1f + 0.14f * sin(angle * 0.12f)

            // Outer rotating cyan arcs
            canvas.save()
            canvas.rotate(angle, cx, cy)
            val rOuter = 104f * pulse
            for (i in 0 until 6) {
                canvas.drawArc(cx - rOuter, cy - rOuter, cx + rOuter, cy + rOuter, i * 60f + 8f, 38f, false, cyanPaint)
            }
            canvas.restore()

            // Mid counter-rotating gold arcs
            canvas.save()
            canvas.rotate(-angle * 1.4f, cx, cy)
            val rMid = 74f * pulse
            for (i in 0 until 4) {
                canvas.drawArc(cx - rMid, cy - rMid, cx + rMid, cy + rMid, i * 90f + 12f, 56f, false, goldPaint)
            }
            canvas.restore()

            // Inner glowing Mind-Stone core
            canvas.drawCircle(cx, cy, 32f * pulse, corePaint)

            // Orbital ticks
            for (i in 0 until 16) {
                val rad = Math.toRadians((i * 22.5 + angle * 0.6))
                val x1 = cx + (52f * cos(rad)).toFloat()
                val y1 = cy + (52f * sin(rad)).toFloat()
                val x2 = cx + ((62f + 8f * pulse) * cos(rad)).toFloat()
                val y2 = cy + ((62f + 8f * pulse) * sin(rad)).toFloat()
                canvas.drawLine(x1, y1, x2, y2, cyanPaint)
            }
        }
    }
}
