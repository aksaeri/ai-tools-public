package com.aksaeri.voicekey

// ---------------------------------------------------------- floating control
//
// The pure decisions behind the floating dictation control: when it is on
// screen and where it may sit. Android-free so the JVM tests reach them, same
// as RecordingUx and the dictation rules.

/** Shared prefs (TranscribeClient.PREFS) keys for the floating control. */
internal const val PREF_FLOATING_ENABLED = "floating_enabled"
internal const val PREF_FLOAT_X = "floating_x" // v1.2 only; read once to migrate
internal const val PREF_FLOAT_RIGHT = "floating_right"
internal const val PREF_FLOAT_Y = "floating_y"

/**
 * Whether the floating control should be on screen.
 *
 * It follows the keyboard: up while a field is focused and a keyboard is on
 * screen, gone when the keyboard goes (2026-10-04). Focus alone is
 * not enough, because Element X, YouTube and most chat apps keep the field
 * focused after the keyboard is dismissed. [keyboardShowing] is null when the
 * service cannot see windows (an install whose grant predates that
 * capability); the control then falls back to following the field.
 *
 * Two overrides. A dictation already under way ([busy]) keeps it up whatever
 * the focus, because the control is the only way to stop that recording or
 * see what became of it. And the user can switch it off. Password fields get
 * no control: a spoken transcript is never a password, the same rule the
 * transcript gate applies.
 */
internal fun controlVisible(
    enabled: Boolean,
    fieldActive: Boolean,
    inputType: Int,
    busy: Boolean,
    keyboardShowing: Boolean? = null,
): Boolean {
    if (!enabled) return false
    if (busy) return true
    return fieldActive && keyboardShowing != false && !isPasswordField(inputType)
}

/** Whether any of the on-screen windows, by AccessibilityWindowInfo type, is a keyboard. */
internal fun imeWindowShowing(windowTypes: List<Int>): Boolean =
    windowTypes.any { it == android.view.accessibility.AccessibilityWindowInfo.TYPE_INPUT_METHOD }

/** Left x for a control [w] wide released at [dropX], snapped to the nearer screen edge. */
internal fun snapX(dropX: Int, w: Int, screenW: Int, margin: Int): Int =
    if (dropX + w / 2 < screenW / 2) margin else screenW - w - margin

/** Top y that keeps a control [h] tall wholly on screen, [margin] clear at both ends. */
internal fun clampY(y: Int, h: Int, screenH: Int, margin: Int): Int =
    y.coerceIn(margin, (screenH - h - margin).coerceAtLeast(margin))

// ------------------------------------------------ design F: one disc
//
// the user condensed the control to a single disc (2026-09-28). One disc has
// one tap, and it records; recovery moved behind a long-press menu. Since
// v1.8 the one exception is held text: a tap inserts it (see micTapAction).

/**
 * A status as the floating control should word it. The shared statuses say
 * "tap ●" (the old keyboard's dot). On the disc, held text comes back with a
 * tap (v1.8); a failed send is retried from the long-press panel.
 */
internal fun floatingStatusText(status: String): String = when (status) {
    STATUS_HELD_FIELD_CHANGED, STATUS_HELD_NO_FIELD, STATUS_INSERT_NO_FIELD -> status.replace("tap ●", "tap")
    else -> status.replace("tap ●", "long-press")
}
