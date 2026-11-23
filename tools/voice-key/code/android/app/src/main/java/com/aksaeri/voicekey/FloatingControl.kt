package com.aksaeri.voicekey

import android.annotation.SuppressLint
import android.content.Context
import android.graphics.Canvas
import android.graphics.Paint
import android.graphics.Rect
import android.graphics.RectF
import android.graphics.Typeface
import android.os.Handler
import android.os.Looper
import android.os.SystemClock
import android.view.HapticFeedbackConstants
import android.view.MotionEvent
import android.view.View
import android.view.ViewConfiguration
import kotlin.math.PI
import kotlin.math.abs
import kotlin.math.cos

/**
 * The floating dictation control, design F "one disc": the user condensed the
 * pill design (E) to a single element (relay, 2026-09-28). All geometry is the
 * F spec block on the design page, in dp, ported verbatim.
 *
 * One 46 dp disc. Its outline carries the connection (solid green, red with a
 * 60 degree gap at the bottom, thin grey while checking), turns amber and
 * pulses when something can be recovered, and becomes the spinner while a
 * dictation is sent. While recording, the row stretches inward into E's
 * 132 dp pill: timer, 2.25 s waveform, and the red stop disc under the thumb.
 *
 * A tap always records. Recovery lives behind a long-press menu the service
 * shows, so the one tap never changes meaning at a bad moment.
 *
 * Drawn in code to keep the app dependency-free. Knows nothing about
 * windows: the service moves the overlay from the drag callbacks.
 */
@SuppressLint("ViewConstructor")
class FloatingControl(context: Context) : View(context) {

    interface Listener {
        /** Start or stop recording. The only thing a tap ever does. */
        fun onRecordTap()
        /** Open the recovery / settings menu. Not offered while recording. */
        fun onLongPress()
        fun onDragStart()
        /** Total displacement in screen pixels since the drag began. */
        fun onDrag(dx: Int, dy: Int)
        fun onDragEnd()
    }

    enum class MicState { IDLE, RECORDING, TRANSCRIBING }

    var listener: Listener? = null

    /** Which screen edge the control is docked to; the pill grows away from it. */
    var dockedRight = true
        set(v) {
            if (field != v) { field = v; invalidate() }
        }

    private val density = resources.displayMetrics.density
    private fun dp(v: Float) = v * density

    // ------------------------------------------------------------------ state

    private var micState = MicState.IDLE
    private var indicator = Connectivity.Indicator.UNKNOWN
    private var recoveryArmed = false
    private var recoveryArmedAt = 0L
    private var recStartAt = 0L
    /** When the pill began collapsing back; -1 when it is not collapsing. */
    private var collapseStartAt = -1L
    private var elapsedMs = 0L

    private class Tick(val t: Long, val level: Float)
    private val ticks = ArrayDeque<Tick>()

    /** Smoothed level for the glow; bars use the raw ticks. */
    private var ls = 0f
    private var lastFrameAt = 0L

    /** True while the view is pill-wide: recording, or collapsing back. */
    private var wide = false

    private fun now() = SystemClock.uptimeMillis()

    fun setMicState(s: MicState) {
        val t = now()
        if (s == MicState.RECORDING && micState != MicState.RECORDING) {
            recStartAt = t
            collapseStartAt = -1L
            ticks.clear()
            ls = 0f
            elapsedMs = 0L
            if (!wide) { wide = true; requestLayout() }
        } else if (micState == MicState.RECORDING && s != MicState.RECORDING) {
            collapseStartAt = t
        }
        micState = s
        invalidate()
    }

    fun setIndicator(i: Connectivity.Indicator) { indicator = i; invalidate() }

    fun setRecovery(armed: Boolean) {
        if (armed && !recoveryArmed) recoveryArmedAt = now()
        recoveryArmed = armed
        invalidate()
    }

    /** One recording tick: elapsed time and the renormalised level (0..1). */
    fun onTick(elapsedMs: Long, level: Float) {
        this.elapsedMs = elapsedMs
        ticks.addLast(Tick(now(), level.coerceIn(0f, 1f)))
        while (ticks.size > MAX_TICKS) ticks.removeFirst()
    }

    override fun onMeasure(widthMeasureSpec: Int, heightMeasureSpec: Int) =
        setMeasuredDimension(widthPx(density, wide), heightPx(density))

    // ------------------------------------------------------------- geometry

    /** Left edge of the disc column: the docked edge side of the view. */
    private val colLeft: Float get() = if (dockedRight && wide) width - dp(COL_DP) else 0f
    private val cx: Float get() = colLeft + dp(R_DP)
    private val cy: Float get() = dp(R_DP)

    /** A column-space x in dp (negative = toward the screen centre) as a view x, mirrored when docked left. */
    private fun mx(x: Float): Float = if (dockedRight) colLeft + dp(x) else colLeft + dp(COL_DP - x)

    // ---------------------------------------------------------------- paints

    private val fill = Paint(Paint.ANTI_ALIAS_FLAG)
    private val stroke = Paint(Paint.ANTI_ALIAS_FLAG).apply {
        style = Paint.Style.STROKE
        strokeCap = Paint.Cap.ROUND
    }
    private val text = Paint(Paint.ANTI_ALIAS_FLAG).apply {
        textAlign = Paint.Align.CENTER
        typeface = Typeface.DEFAULT_BOLD
    }
    private val tmp = RectF()
    private val bounds = Rect()

    // ---------------------------------------------------------------- drawing

    override fun onDraw(canvas: Canvas) {
        val t = now()
        val dt = if (lastFrameAt == 0L) 16f else (t - lastFrameAt).toFloat().coerceIn(0f, 100f)
        lastFrameAt = t
        val rec = micState == MicState.RECORDING
        val tr = micState == MicState.TRANSCRIBING
        ls = smoothLevel(ls, if (rec) ticks.lastOrNull()?.level ?: 0f else 0f, dt)

        // Pill growth: out over 220 ms on start, back over 180 ms on stop.
        val g = when {
            rec -> easeOutCubic((t - recStartAt) / 220f)
            collapseStartAt >= 0 -> 1f - easeOutCubic((t - collapseStartAt) / 180f)
            else -> 0f
        }
        if (!rec && collapseStartAt >= 0 && t - collapseStartAt >= 180) {
            collapseStartAt = -1L
            if (wide) { wide = false; requestLayout() }
        }

        // The pill body, behind everything in the row.
        if (g > 0.01f) {
            val a = mx(-PILL_DP * g)
            val b = mx(COL_DP)
            tmp.set(minOf(a, b), 0f, maxOf(a, b), dp(COL_DP))
            fill.color = DISC
            canvas.drawRoundRect(tmp, dp(R_DP), dp(R_DP), fill)
            tmp.inset(dp(0.5f), dp(0.5f))
            stroke.color = EDGE
            stroke.strokeWidth = dp(1f)
            stroke.strokeCap = Paint.Cap.ROUND
            canvas.drawRoundRect(tmp, dp(R_DP - 0.5f), dp(R_DP - 0.5f), stroke)
        }

        if (rec) {
            // Contents fade in over the last 40% of the growth.
            val a = ((g - 0.6f) / 0.4f).coerceIn(0f, 1f)
            drawTimer(canvas, a)
            drawBars(canvas, t, a)
            // Stop disc: red, a glow that swells with the voice, a 12 dp square.
            // No outline while recording.
            fill.color = REC
            canvas.drawCircle(cx, cy, dp(R_DP), fill)
            fill.color = FG
            fill.alpha = ((0.10f + 0.22f * ls) * 255).toInt()
            canvas.drawCircle(cx, cy, dp(12f + 9f * ls), fill)
            fill.alpha = 255
            val s = dp(6f)
            tmp.set(cx - s, cy - s, cx + s, cy + s)
            canvas.drawRoundRect(tmp, dp(2.5f), dp(2.5f), fill)
        } else if (tr) {
            // The outline is the spinner; the mic greys out as one layer.
            darkDisc(canvas, cx, cy, DISC_MUTED)
            micGlyph(canvas, cx, cy, 110)
            spinner(canvas, t)
        } else {
            darkDisc(canvas, cx, cy, DISC)
            micGlyph(canvas, cx, cy, 255)
            if (recoveryArmed) recoveryOutline(canvas, t - recoveryArmedAt) else connectionOutline(canvas)
        }

        val holding = holdStartAt >= 0 && !rec
        if (holding) holdRing(canvas, t - holdStartAt)

        val pulsing = recoveryArmed && t - recoveryArmedAt < RECOVERY_PULSE_MS
        if (rec || tr || collapseStartAt >= 0 || pulsing || holding) postInvalidateOnAnimation()
    }

    private fun darkDisc(canvas: Canvas, x: Float, y: Float, color: Int) {
        fill.color = color
        canvas.drawCircle(x, y, dp(R_DP), fill)
        stroke.color = EDGE
        stroke.strokeWidth = dp(1f)
        canvas.drawCircle(x, y, dp(R_DP - 0.5f), stroke)
    }

    /** The connection, as the disc's outline: coded by shape as well as colour. */
    private fun connectionOutline(canvas: Canvas) {
        stroke.strokeCap = Paint.Cap.BUTT
        when (indicator) {
            Connectivity.Indicator.OK -> {
                stroke.color = OK
                stroke.strokeWidth = dp(2.5f)
                canvas.drawCircle(cx, cy, dp(21.5f), stroke)
            }
            Connectivity.Indicator.UNREACHABLE -> {
                // A 60 degree gap centred at the bottom. BUTT caps: ROUND caps
                // would eat about 7 degrees of it.
                stroke.color = BAD
                stroke.strokeWidth = dp(2.5f)
                tmp.set(cx - dp(21.5f), cy - dp(21.5f), cx + dp(21.5f), cy + dp(21.5f))
                canvas.drawArc(tmp, 120f, 300f, false, stroke)
            }
            Connectivity.Indicator.UNKNOWN -> {
                stroke.color = UNKNOWN
                stroke.strokeWidth = dp(1.5f)
                canvas.drawCircle(cx, cy, dp(22f), stroke)
            }
        }
        stroke.strokeCap = Paint.Cap.ROUND
    }

    /**
     * Amber outline when something can be recovered: pulses four times when
     * armed, then holds. It thickens inward so the outer edge never leaves the
     * 46 dp window.
     */
    private fun recoveryOutline(canvas: Canvas, age: Long) {
        val s = if (age < RECOVERY_PULSE_MS) ((1 - cos(2 * PI * age / 1600.0)) / 2).toFloat() else 0f
        val w = 2.5f + 1.0f * s
        stroke.color = AMBER
        stroke.alpha = ((1f - 0.45f * s) * 255).toInt()
        stroke.strokeWidth = dp(w)
        canvas.drawCircle(cx, cy, dp(22.75f - w / 2f), stroke)
        stroke.alpha = 255
    }

    /**
     * The hold ring: fills clockwise from the top over the long-press time,
     * on the disc's own outline (it replaces the status colour while held),
     * so the window and the drag target keep their size.
     */
    private fun holdRing(canvas: Canvas, elapsed: Long) {
        val f = holdRingFraction(elapsed, ViewConfiguration.getLongPressTimeout().toLong())
        stroke.strokeWidth = dp(2.5f)
        stroke.color = DISC
        canvas.drawCircle(cx, cy, dp(21.5f), stroke)
        stroke.color = HOLD
        tmp.set(cx - dp(21.5f), cy - dp(21.5f), cx + dp(21.5f), cy + dp(21.5f))
        canvas.drawArc(tmp, -90f, 360f * f, false, stroke)
    }

    /** A 100 degree arc spinning round the disc edge every 900 ms, over a faint track. */
    private fun spinner(canvas: Canvas, t: Long) {
        stroke.strokeWidth = dp(2.5f)
        stroke.color = TRACK
        canvas.drawCircle(cx, cy, dp(21.5f), stroke)
        stroke.color = FG
        tmp.set(cx - dp(21.5f), cy - dp(21.5f), cx + dp(21.5f), cy + dp(21.5f))
        canvas.drawArc(tmp, -90f + 360f * (t % 900) / 900f, 100f, false, stroke)
    }

    /**
     * The mic, drawn opaque into one layer and faded as a whole. Drawing its
     * three overlapping parts each at partial alpha darkened the joins
     * (the user spotted it, 2026-09-28).
     */
    private fun micGlyph(canvas: Canvas, x: Float, y: Float, alpha: Int) {
        tmp.set(x - dp(9f), y - dp(11.5f), x + dp(9f), y + dp(11.5f))
        val save = canvas.saveLayerAlpha(tmp, alpha)
        fill.color = FG
        tmp.set(x - dp(3.75f), y - dp(10.5f), x + dp(3.75f), y + dp(2f))
        canvas.drawRoundRect(tmp, dp(3.75f), dp(3.75f), fill)
        stroke.color = FG
        stroke.strokeWidth = dp(2f)
        tmp.set(x - dp(7f), y - dp(1.5f) - dp(7f), x + dp(7f), y - dp(1.5f) + dp(7f))
        canvas.drawArc(tmp, 0f, 180f, false, stroke)
        canvas.drawLine(x, y + dp(5.5f), x, y + dp(9.5f), stroke)
        canvas.restoreToCount(save)
    }

    private fun drawTimer(canvas: Canvas, alpha: Float) {
        text.textSize = dp(13f)
        text.color = if (elapsedMs >= MAX_RECORDING_MS - CAP_WARNING_MS) AMBER_TEXT else FG
        text.alpha = (alpha * 255).toInt()
        text.getTextBounds("0", 0, 1, bounds)
        canvas.drawText(floatingTimerLabel(elapsedMs, MAX_RECORDING_MS), mx(-58f), cy + bounds.height() / 2f, text)
    }

    /** Nine bars, one per tick, gliding away from the stop disc and fading out. */
    private fun drawBars(canvas: Canvas, t: Long, alpha: Float) {
        stroke.color = BAR
        stroke.strokeWidth = dp(2f)
        for (k in ticks) {
            val age = (t - k.t) / 250f
            if (age > 9f) continue
            val h = dp(0.75f + 9f * k.level * easeOutCubic((t - k.t) / 120f))
            val x = mx(-6f - 4f * age)
            stroke.alpha = (alpha * ((9f - age) / 2f).coerceIn(0f, 1f) * 255).toInt()
            canvas.drawLine(x, cy - h, x, cy + h, stroke)
        }
        stroke.alpha = 255
    }

    // ------------------------------------------------------------------ touch

    private val slop = ViewConfiguration.get(context).scaledTouchSlop
    private val ui = Handler(Looper.getMainLooper())
    private var downRawX = 0f
    private var downRawY = 0f
    private var dragging = false
    private var longPressed = false
    /** When the current press began, for the hold ring; -1 when not holding. */
    private var holdStartAt = -1L

    private fun endHold() {
        if (holdStartAt >= 0) { holdStartAt = -1L; invalidate() }
    }

    private val longPress = Runnable {
        endHold()
        if (!dragging && micState != MicState.RECORDING) {
            longPressed = true
            performHapticFeedback(HapticFeedbackConstants.LONG_PRESS)
            listener?.onLongPress()
        }
    }

    @SuppressLint("ClickableViewAccessibility")
    override fun onTouchEvent(e: MotionEvent): Boolean {
        when (e.actionMasked) {
            MotionEvent.ACTION_DOWN -> {
                downRawX = e.rawX
                downRawY = e.rawY
                dragging = false
                longPressed = false
                if (micState != MicState.RECORDING) { holdStartAt = now(); postInvalidateOnAnimation() }
                ui.postDelayed(longPress, ViewConfiguration.getLongPressTimeout().toLong())
            }
            MotionEvent.ACTION_MOVE -> {
                val dx = e.rawX - downRawX
                val dy = e.rawY - downRawY
                if (!dragging && (abs(dx) > slop || abs(dy) > slop)) {
                    dragging = true
                    ui.removeCallbacks(longPress)
                    endHold()
                    listener?.onDragStart()
                }
                if (dragging) listener?.onDrag(dx.toInt(), dy.toInt())
            }
            MotionEvent.ACTION_UP -> {
                ui.removeCallbacks(longPress)
                endHold()
                when {
                    dragging -> listener?.onDragEnd()
                    longPressed -> {}
                    // Anywhere in the window: the disc, or the whole pill.
                    else -> listener?.onRecordTap()
                }
            }
            MotionEvent.ACTION_CANCEL -> {
                ui.removeCallbacks(longPress)
                endHold()
                if (dragging) listener?.onDragEnd()
            }
        }
        return true
    }

    companion object {
        const val COL_DP = 46f
        const val R_DP = 23f
        /** How far the pill reaches in from the disc column. */
        const val PILL_DP = 86f
        private const val MAX_TICKS = 12
        private const val RECOVERY_PULSE_MS = 6400L

        fun widthPx(density: Float, wide: Boolean) = ((if (wide) COL_DP + PILL_DP else COL_DP) * density).toInt()
        fun heightPx(density: Float) = (COL_DP * density).toInt()

        // Colours from the design spec (ARGB).
        private const val DISC = 0xE6202124.toInt()
        private const val DISC_MUTED = 0xB3202124.toInt()
        private const val EDGE = 0x29FFFFFF
        private const val TRACK = 0x2EFFFFFF
        private const val FG = 0xFFFFFFFF.toInt()
        private const val OK = 0xFF34A853.toInt()
        private const val BAD = 0xFFEA4335.toInt()
        private const val UNKNOWN = 0xFF9AA0A6.toInt()
        private const val AMBER = 0xFFFBBC04.toInt()
        private const val HOLD = 0xFF1A73E8.toInt()
        private const val AMBER_TEXT = 0xFFFDD663.toInt()
        private const val REC = 0xFFD93025.toInt()
        private const val BAR = 0xFFF28B82.toInt()
    }
}
