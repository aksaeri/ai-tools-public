package com.aksaeri.voicekey

import java.io.File
import java.text.SimpleDateFormat
import java.util.Date
import java.util.Locale

/**
 * A small persistent log of everything the status bar has said, with the full
 * untruncated detail, readable and copyable from SettingsActivity.
 *
 * Exists because the only other home for the detail is logcat, which needs
 * adb — an app cannot read even its own logcat output since Android 4.1 —
 * so on the phone a failure's explanation was unreachable exactly when it
 * was needed. Every status funnels through DictationEngine.showStatus,
 * which appends here; the file lives in filesDir and survives the app's
 * process being killed, which happens constantly.
 *
 * Format: one line per entry, tab-separated, with tabs/newlines/backslashes
 * escaped. Deliberately not JSON — org.json is a stub on the JVM test
 * classpath, and a log this simple doesn't need it.
 *
 * Single-threaded by construction: every append happens on the main
 * thread (showStatus is main-thread-only, and the transcribe callback is
 * main.post'ed). The writes are small — a full 50-line file is ~20 KB — so
 * doing them inline costs less than the machinery to move them off-thread.
 */
internal object StatusLog {

    const val FILE_NAME = "status-log.tsv"
    const val MAX_LINES = 50

    data class Entry(val ts: Long, val shown: String, val detail: String)

    /** Append one entry, trimming the file back to [MAX_LINES] when it grows. */
    fun append(dir: File, ts: Long, shown: String, detail: String) {
        try {
            val f = File(dir, FILE_NAME)
            f.appendText(encodeStatusLine(ts, shown, detail) + "\n")
            val lines = f.readLines()
            if (lines.size > MAX_LINES) {
                // Eager rather than amortised: the cap is the contract Settings
                // shows, and a full rewrite is ~20 KB — cheaper than explaining
                // why the log sometimes holds half again more.
                f.writeText(lines.takeLast(MAX_LINES).joinToString("\n") + "\n")
            }
        } catch (_: Exception) {
            // The log must never take dictation down; a failure to record a
            // status is strictly less important than the status itself.
        }
    }

    /** All decodable entries, oldest first. Missing file → empty. */
    fun readAll(dir: File): List<Entry> {
        val f = File(dir, FILE_NAME)
        if (!f.exists()) return emptyList()
        return try {
            f.readLines().mapNotNull(::decodeStatusLine)
        } catch (_: Exception) {
            emptyList()
        }
    }

    /** Human-readable, newest first — what Settings shows and Copy copies. */
    fun render(entries: List<Entry>): String {
        if (entries.isEmpty()) return "(nothing logged yet)"
        val fmt = SimpleDateFormat("MM-dd HH:mm:ss", Locale.US)
        return entries.asReversed().joinToString("\n\n") { e ->
            val detail =
                if (e.detail == e.shown) "" else "\n" + e.detail.prependIndent("    ")
            "${fmt.format(Date(e.ts))}  ${e.shown}$detail"
        }
    }
}

internal fun tsvEscape(s: String): String = buildString(s.length) {
    for (c in s) when (c) {
        '\\' -> append("\\\\")
        '\t' -> append("\\t")
        '\n' -> append("\\n")
        '\r' -> append("\\r")
        else -> append(c)
    }
}

internal fun tsvUnescape(s: String): String = buildString(s.length) {
    var i = 0
    while (i < s.length) {
        val c = s[i]
        if (c == '\\' && i + 1 < s.length) {
            when (s[i + 1]) {
                '\\' -> append('\\')
                't' -> append('\t')
                'n' -> append('\n')
                'r' -> append('\r')
                else -> append(s[i + 1])
            }
            i += 2
        } else {
            append(c)
            i += 1
        }
    }
}

/** One log line for [ts]/[shown]/[detail]; single-line, tab-separated. */
internal fun encodeStatusLine(ts: Long, shown: String, detail: String): String =
    "$ts\t${tsvEscape(shown)}\t${tsvEscape(detail)}"

/** Inverse of [encodeStatusLine]; null for anything malformed. */
internal fun decodeStatusLine(line: String): StatusLog.Entry? {
    val parts = line.split('\t')
    if (parts.size != 3) return null
    val ts = parts[0].toLongOrNull() ?: return null
    return StatusLog.Entry(ts, tsvUnescape(parts[1]), tsvUnescape(parts[2]))
}
