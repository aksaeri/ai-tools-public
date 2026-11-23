package com.aksaeri.voicekey

// The pure wording behind Settings' cards (v1.8, design/v1.8-mockups/Settings.dc.html).

/**
 * The connection card's two lines: a status, and either when the server last
 * answered or why it can't be reached, in plain words. [secondsAgo] is null
 * when it hasn't answered this run.
 */
internal fun connectionSummary(
    indicator: Connectivity.Indicator,
    detail: String?,
    secondsAgo: Long?,
): Pair<String, String> = when (indicator) {
    Connectivity.Indicator.OK -> "Connected" to when {
        secondsAgo == null -> ""
        secondsAgo < 1 -> "Server answered just now"
        secondsAgo < 60 -> "Server answered $secondsAgo s ago"
        else -> "Server answered ${secondsAgo / 60} min ago"
    }
    Connectivity.Indicator.UNREACHABLE -> "Can't reach the server" to
        ("Is the private network on?" + (detail?.let { " ($it)" } ?: ""))
    Connectivity.Indicator.UNKNOWN -> "Checking…" to ""
}
