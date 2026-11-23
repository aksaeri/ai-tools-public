package com.aksaeri.voicekey

// ------------------------------------------------- the recent-dictations panel
//
// v1.8 (2026-10-24): a long-press opens a keyboard-sized panel of the last
// three dictations, so one recorded before going off to copy a link can be
// pulled back into the field. Android-free, like FloatingRules.

internal enum class RowKind { HELD_NOW, HELD_EARLIER, SENT, FAILED, FAILED_GONE }

internal enum class RowAction { INSERT, RETRY, NONE }

internal data class PanelRow(
    val clip: String,
    val kind: RowKind,
    val label: String,
    val snippet: String,
    val action: RowAction,
    val text: String,
)

/**
 * The panel's rows from [history] (oldest first, as stored): the held slot
 * ([heldClip]) pinned first, then the newest others, [max] in all. A failed
 * row offers Retry only while its audio is still in the cache ([clipExists]).
 */
internal fun panelRows(
    history: List<DictationHistory.Entry>,
    heldClip: String?,
    clipExists: (String) -> Boolean,
    now: Long,
    max: Int = 3,
): List<PanelRow> {
    val newestFirst = history.asReversed()
    val pinned = newestFirst.filter { it.clip == heldClip }
    return (pinned + newestFirst.filter { it.clip != heldClip })
        .take(max)
        .map { panelRow(it, it.clip == heldClip, clipExists, now) }
}

private fun panelRow(
    e: DictationHistory.Entry,
    isHeldSlot: Boolean,
    clipExists: (String) -> Boolean,
    now: Long,
): PanelRow {
    val ago = agoText(now - e.ts)
    return when (e.status) {
        DictationHistory.Status.HELD ->
            if (isHeldSlot) PanelRow(e.clip, RowKind.HELD_NOW, "Held · $ago", firstLine(e.text), RowAction.INSERT, e.text)
            else PanelRow(e.clip, RowKind.HELD_EARLIER, "Held earlier · $ago", firstLine(e.text), RowAction.INSERT, e.text)
        DictationHistory.Status.SENT ->
            if (e.text.isBlank()) PanelRow(e.clip, RowKind.SENT, "Sent · $ago", "Heard nothing", RowAction.NONE, e.text)
            else PanelRow(e.clip, RowKind.SENT, "Sent · $ago", firstLine(e.text), RowAction.INSERT, e.text)
        DictationHistory.Status.FAILED ->
            if (clipExists(e.clip)) {
                PanelRow(e.clip, RowKind.FAILED, "Couldn't send · $ago",
                    "Recording saved, not transcribed yet", RowAction.RETRY, e.text)
            } else {
                PanelRow(e.clip, RowKind.FAILED_GONE, "Couldn't send · $ago",
                    "Audio no longer kept", RowAction.NONE, e.text)
            }
    }
}

/** How long ago, in the panel's words. */
internal fun agoText(ms: Long): String {
    val min = ms / 60_000
    val h = ms / 3_600_000
    val days = ms / 86_400_000
    return when {
        min < 1 -> "just now"
        h < 1 -> "$min min ago"
        days < 1 -> "$h h ago"
        days == 1L -> "1 day ago"
        else -> "$days days ago"
    }
}

/** [text] on one line, cut at a word boundary to at most [maxChars] plus an ellipsis. */
internal fun firstLine(text: String, maxChars: Int = 60): String {
    val one = text.replace(Regex("\\s+"), " ").trim()
    if (one.length <= maxChars) return one
    val head = one.substring(0, maxChars)
    val cut = head.lastIndexOf(' ').takeIf { it > 0 } ?: maxChars
    return head.substring(0, cut).trimEnd() + "…"
}

/**
 * The panel's frame, `[left, top, width, height]` in screen pixels: exactly
 * the keyboard's area when one is on screen ([imeTop]), so the field being
 * typed into stays visible; otherwise a [fallbackHeightPx] bottom panel (the
 * disc stays up without a keyboard while recording or sending).
 */
internal fun panelBounds(imeTop: Int?, screenW: Int, screenH: Int, fallbackHeightPx: Int): IntArray =
    if (imeTop != null && imeTop in 1 until screenH) intArrayOf(0, imeTop, screenW, screenH - imeTop)
    else intArrayOf(0, screenH - fallbackHeightPx, screenW, fallbackHeightPx)
