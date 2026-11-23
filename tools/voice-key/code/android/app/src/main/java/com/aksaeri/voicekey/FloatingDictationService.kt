package com.aksaeri.voicekey

import android.accessibilityservice.AccessibilityService
import android.accessibilityservice.AccessibilityServiceInfo
import android.accessibilityservice.InputMethod
import android.content.Context
import android.content.Intent
import android.content.res.Configuration
import android.graphics.PixelFormat
import android.graphics.Rect
import android.media.MediaRecorder
import android.view.Gravity
import android.view.MotionEvent
import android.view.View
import android.view.WindowManager
import android.view.accessibility.AccessibilityEvent
import android.view.accessibility.AccessibilityWindowInfo
import android.view.inputmethod.EditorInfo
import android.widget.Toast
import java.io.File

private const val TAG = "VoiceKey"

/**
 * Dictation beside any keyboard (2026-09-28): a floating control,
 * shown while a field is being edited, that records and commits into that field
 * while Gboard stays up.
 *
 * Why this is possible, and was not believed to be in August: since API 33,
 * FLAG_INPUT_METHOD_EDITOR gives an accessibility service a commitText-capable
 * InputConnection, and AOSP binds accessibility services with
 * BIND_INCLUDE_CAPABILITIES and lets them capture VOICE_RECOGNITION audio
 * (AudioPolicyService's a11y rule). Evidence in the spec.
 */
class FloatingDictationService : AccessibilityService(), DictationHost, FloatingControl.Listener {

    companion object {
        @Volatile private var instance: FloatingDictationService? = null

        /** Re-decide whether the control shows; safe from any thread, a no-op when not running. */
        fun refreshVisibility() {
            val s = instance ?: return
            s.mainExecutor.execute { s.updateVisibility() }
        }
    }

    private var engine: DictationEngine? = null
    private var wm: WindowManager? = null
    private var control: FloatingControl? = null

    /** The long-press panel's window, while it is open. */
    private var panel: View? = null
    private var params: WindowManager.LayoutParams? = null
    private var dragOriginX = 0
    private var dragOriginY = 0

    /** Which edge the control is docked to; the window is anchored there. */
    private var dockedRight = true

    // The field, as the input-method path reports it. See FieldTracker.
    private var fieldEpoch = 0
    private var fieldActive = false
    private var fieldInputType = 0

    private val prefs get() = getSharedPreferences(TranscribeClient.PREFS, Context.MODE_PRIVATE)
    private val margin get() = (8 * resources.displayMetrics.density).toInt()

    override fun onServiceConnected() {
        super.onServiceConnected()
        instance = this
        engine = DictationEngine(
            this, this, MediaRecorder.AudioSource.VOICE_RECOGNITION, TAG,
            TranscribeClient.LABEL_FLOATING, source = "floating",
        )
        wm = getSystemService(WINDOW_SERVICE) as WindowManager
        addControl()
        updateVisibility()
        engine?.refreshIndicator()
    }

    override fun onCreateInputMethod(): InputMethod = FieldTracker()

    /**
     * Tracks the focused editor for the engine, as an IME's
     * onStartInput/onFinishInput would: a non-restarting start is a new field, and a
     * finish means whatever comes back for the old field comes back too late.
     */
    private inner class FieldTracker : InputMethod(this@FloatingDictationService) {
        override fun onStartInput(attribute: EditorInfo, restarting: Boolean) {
            super.onStartInput(attribute, restarting)
            if (!restarting) fieldEpoch++
            fieldActive = true
            fieldInputType = attribute.inputType
            updateVisibility()
        }

        override fun onFinishInput() {
            super.onFinishInput()
            fieldActive = false
            fieldInputType = 0
            fieldEpoch++
            updateVisibility()
        }
    }

    /** A window came or went: possibly the keyboard, so re-decide. */
    override fun onAccessibilityEvent(event: AccessibilityEvent?) {
        if (event?.eventType == AccessibilityEvent.TYPE_WINDOWS_CHANGED) updateVisibility()
    }

    /**
     * Whether a keyboard window is on screen, or null when this service
     * cannot see windows: an install enabled before v1.5 may still hold the
     * old grant without window access, and then the control follows the
     * field as it used to. Reads window types only.
     */
    private fun keyboardShowing(): Boolean? {
        val canSee = ((serviceInfo?.capabilities ?: 0) and
            AccessibilityServiceInfo.CAPABILITY_CAN_RETRIEVE_WINDOW_CONTENT) != 0
        if (!canSee) return null
        return imeWindowShowing(windows.map { it.type })
    }

    override fun onInterrupt() {}

    // --------------------------------------------------------------- window

    private fun addControl() {
        val c = FloatingControl(this)
        c.listener = this
        val d = resources.displayMetrics.density
        val (sw, sh) = screenSize()
        val p = WindowManager.LayoutParams(
            WindowManager.LayoutParams.WRAP_CONTENT,
            WindowManager.LayoutParams.WRAP_CONTENT,
            WindowManager.LayoutParams.TYPE_ACCESSIBILITY_OVERLAY,
            // Never focusable: taking focus would pull it off the text field
            // and dismiss the keyboard, the one thing this must not do.
            WindowManager.LayoutParams.FLAG_NOT_FOCUSABLE or
                WindowManager.LayoutParams.FLAG_NOT_TOUCH_MODAL,
            PixelFormat.TRANSLUCENT,
        )
        dockedRight = when {
            prefs.contains(PREF_FLOAT_RIGHT) -> prefs.getBoolean(PREF_FLOAT_RIGHT, true)
            // v1.2 saved a left x; keep whichever side that was on.
            prefs.contains(PREF_FLOAT_X) ->
                snapX(prefs.getInt(PREF_FLOAT_X, 0), FloatingControl.widthPx(d, false), sw, margin) > margin
            else -> true
        }
        p.y = clampY(prefs.getInt(PREF_FLOAT_Y, (sh * 0.35f).toInt()), FloatingControl.heightPx(d), sh, margin)
        applyDock(p, c)
        c.visibility = View.GONE
        wm?.addView(c, p)
        control = c
        params = p
    }

    /**
     * Anchor the window to its docked edge. The pill design (E) widens the
     * control from 46 to 132 dp while recording; anchored at the edge, that
     * growth goes toward the screen centre and the discs never move.
     */
    private fun applyDock(p: WindowManager.LayoutParams, c: FloatingControl) {
        p.gravity = Gravity.TOP or (if (dockedRight) Gravity.END else Gravity.START)
        p.x = margin
        c.dockedRight = dockedRight
    }

    private fun screenSize(): Pair<Int, Int> {
        val b = (wm ?: getSystemService(WINDOW_SERVICE) as WindowManager).currentWindowMetrics.bounds
        return b.width() to b.height()
    }

    private fun updateVisibility() {
        val c = control ?: return
        val show = controlVisible(
            enabled = prefs.getBoolean(PREF_FLOATING_ENABLED, true),
            fieldActive = fieldActive,
            inputType = fieldInputType,
            busy = engine?.state?.let { it != DictationEngine.State.IDLE } ?: false,
            keyboardShowing = keyboardShowing(),
        )
        val wasShown = c.visibility == View.VISIBLE
        c.visibility = if (show) View.VISIBLE else View.GONE
        if (!show) dismissPanel()
        // Each appearance re-checks the server; checking only at service
        // start left the outline red
        // after an outage ended.
        if (show && !wasShown) engine?.refreshIndicator()
    }

    override fun onConfigurationChanged(newConfig: Configuration) {
        super.onConfigurationChanged(newConfig)
        // Rotation: the edge anchor holds the side; just keep it on screen.
        val c = control ?: return
        val p = params ?: return
        val (_, sh) = screenSize()
        p.y = clampY(p.y, FloatingControl.heightPx(resources.displayMetrics.density), sh, margin)
        wm?.updateViewLayout(c, p)
    }

    // ------------------------------------------------------ control events

    override fun onRecordTap() {
        dismissPanel()
        engine?.onMicTap()
    }

    override fun onLongPress() = showPanel()

    private fun openSettings() {
        startActivity(Intent(this, SettingsActivity::class.java).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK))
    }

    // ------------------------------------------------------ long-press panel
    //
    // v1.8: the long-press opens the last three dictations over the keyboard's
    // area (design/v1.8-mockups/Menu.dc.html). Like the disc, it never takes
    // focus, so Insert lands in the field that was being typed into.

    private fun showPanel() {
        dismissPanel()
        val e = engine ?: return
        val d = resources.displayMetrics.density
        val (sw, sh) = screenSize()
        val rows = panelRows(
            DictationHistory.readAll(filesDir),
            heldClip = e.heldClip(),
            clipExists = { File(cacheDir, it).exists() },
            now = System.currentTimeMillis(),
        )
        val (left, top, w, h) = panelBounds(imeTop(), sw, sh, (300 * d).toInt()).toList()
        val view = FloatingPanel(
            this,
            rows,
            onRow = { r ->
                dismissPanel()
                when (r.action) {
                    RowAction.INSERT -> e.insertEntry(r.clip, r.text)
                    RowAction.RETRY -> e.retryClip(r.clip)
                    RowAction.NONE -> {}
                }
            },
            onNewRecording = { dismissPanel(); e.startRecordingNow() },
            onSettings = { dismissPanel(); openSettings() },
            onClose = { dismissPanel() },
        )
        view.setOnTouchListener { _, ev ->
            if (ev.actionMasked == MotionEvent.ACTION_OUTSIDE) { dismissPanel(); true } else false
        }
        val lp = WindowManager.LayoutParams(
            w,
            h,
            WindowManager.LayoutParams.TYPE_ACCESSIBILITY_OVERLAY,
            WindowManager.LayoutParams.FLAG_NOT_FOCUSABLE or
                WindowManager.LayoutParams.FLAG_NOT_TOUCH_MODAL or
                WindowManager.LayoutParams.FLAG_WATCH_OUTSIDE_TOUCH,
            PixelFormat.TRANSLUCENT,
        )
        lp.gravity = Gravity.TOP or Gravity.START
        lp.x = left
        lp.y = top
        wm?.addView(view, lp)
        panel = view
        raiseControl()
    }

    /** The keyboard window's top edge on screen, or null with no keyboard (or no window access). */
    private fun imeTop(): Int? {
        if (keyboardShowing() != true) return null
        val ime = windows.firstOrNull { it.type == AccessibilityWindowInfo.TYPE_INPUT_METHOD } ?: return null
        return Rect().also { ime.getBoundsInScreen(it) }.top
    }

    /** Re-add the disc above the panel, so it stays visible and tappable. */
    private fun raiseControl() {
        val c = control ?: return
        val p = params ?: return
        try {
            wm?.removeView(c)
            wm?.addView(c, p)
        } catch (_: Exception) {}
    }

    private fun dismissPanel() {
        val m = panel ?: return
        panel = null
        try { wm?.removeView(m) } catch (_: Exception) {}
    }

    override fun onDragStart() {
        dismissPanel()
        val c = control ?: return
        val p = params ?: return
        // Leave the edge anchor while dragging: move by absolute left x.
        val (sw, _) = screenSize()
        val absX = if (dockedRight) sw - c.width - margin else margin
        p.gravity = Gravity.TOP or Gravity.START
        p.x = absX
        dragOriginX = absX
        dragOriginY = p.y
        wm?.updateViewLayout(c, p)
    }

    override fun onDrag(dx: Int, dy: Int) {
        val c = control ?: return
        val p = params ?: return
        p.x = dragOriginX + dx
        p.y = dragOriginY + dy
        wm?.updateViewLayout(c, p)
    }

    override fun onDragEnd() {
        val c = control ?: return
        val p = params ?: return
        val (sw, sh) = screenSize()
        dockedRight = snapX(p.x, c.width, sw, margin) > margin
        p.y = clampY(p.y, FloatingControl.heightPx(resources.displayMetrics.density), sh, margin)
        applyDock(p, c)
        wm?.updateViewLayout(c, p)
        prefs.edit().putBoolean(PREF_FLOAT_RIGHT, dockedRight).putInt(PREF_FLOAT_Y, p.y).apply()
    }

    // ----------------------------------------------------------- the host

    override fun fieldEpoch() = fieldEpoch

    override fun sink(): TextSink? {
        if (!fieldActive) return null
        val ic = inputMethod?.currentInputConnection ?: return null
        return A11ySink(ic)
    }

    override fun inputType() = fieldInputType

    override fun onStateChanged(state: DictationEngine.State) {
        dismissPanel()
        control?.setMicState(
            when (state) {
                DictationEngine.State.IDLE -> FloatingControl.MicState.IDLE
                DictationEngine.State.RECORDING -> FloatingControl.MicState.RECORDING
                DictationEngine.State.TRANSCRIBING -> FloatingControl.MicState.TRANSCRIBING
            },
        )
        updateVisibility()
    }

    override fun onRecoveryChanged(armed: Boolean) { control?.setRecovery(armed) }

    override fun onRecordingTick(elapsedMs: Long, levels: String, level: Float) {
        control?.onTick(elapsedMs, level)
    }

    /**
     * The control has no text slot, so statuses surface as a toast. Sticky
     * ones ("Sending…") are progress, already shown on the status disc, so
     * they are skipped rather than toasted.
     */
    override fun showTransient(text: String, sticky: Boolean) {
        if (!sticky && text.isNotBlank()) Toast.makeText(this, floatingStatusText(text), Toast.LENGTH_SHORT).show()
    }

    override fun onIndicator(indicator: Connectivity.Indicator) { control?.setIndicator(indicator) }

    override fun onCommitted() {}

    override fun onDestroy() {
        instance = null
        dismissPanel()
        engine?.release()
        control?.let { wm?.removeView(it) }
        control = null
        super.onDestroy()
    }
}

/**
 * The focused field through the accessibility input path. Only the character
 * before the cursor is ever read, for the glue-space rule.
 */
private class A11ySink(private val ic: InputMethod.AccessibilityInputConnection) : TextSink {
    override fun textBeforeCursor(n: Int): CharSequence? {
        val st = ic.getSurroundingText(n, 0, 0) ?: return null
        return st.text.subSequence(0, st.selectionStart.coerceIn(0, st.text.length))
    }

    override fun commit(text: String) = ic.commitText(text, 1, null)
}
