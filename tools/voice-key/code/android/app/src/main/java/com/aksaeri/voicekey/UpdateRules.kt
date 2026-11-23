package com.aksaeri.voicekey

import java.net.URI

// ------------------------------------------------------- updating from Settings
//
// v1.8 (2026-10-24): Settings checks the server's dist/version.json and installs
// a newer APK, after Android's own confirmation. Pure, so the JVM tests reach
// it; org.json is a stub there, hence the regexes.

internal data class VersionInfo(val code: Int, val name: String, val sha256: String, val size: Long)

private fun field(text: String, key: String, value: String): String? =
    Regex("\"$key\"\\s*:\\s*$value").find(text)?.groupValues?.get(1)

/** The version file written by tools/deliver.sh, or null if anything is missing or mistyped. */
internal fun parseVersionInfo(text: String): VersionInfo? {
    val code = field(text, "versionCode", "(\\d+)")?.toIntOrNull() ?: return null
    val name = field(text, "versionName", "\"([^\"]*)\"") ?: return null
    val sha = field(text, "sha256", "\"([0-9a-fA-F]+)\"") ?: return null
    val size = field(text, "size", "(\\d+)")?.toLongOrNull() ?: return null
    return VersionInfo(code, name, sha, size)
}

/** Same scheme and host as the dictation server ([serverBase], e.g. https://host/voice), at [path]. */
private fun onServerHost(serverBase: String, path: String): String? = try {
    val u = URI(serverBase.trim())
    if (u.scheme == null || u.host == null) null
    else URI(u.scheme, null, u.host, u.port, path, null, null).toString()
} catch (_: Exception) {
    null
}

internal fun versionJsonUrl(serverBase: String): String? = onServerHost(serverBase, "/voice-key/version.json")

internal fun apkUrl(serverBase: String): String? = onServerHost(serverBase, "/voice-key/voice-key.apk")

internal fun isNewer(remote: Int, local: Int): Boolean = remote > local

/**
 * Whether a finished download is the file [info] describes. Catches truncation
 * and corruption; a foreign APK is refused by Android itself, since an update
 * must carry the installed app's signing key.
 */
internal fun verifyDownload(bytesRead: Long, sha256Hex: String, info: VersionInfo): Boolean =
    bytesRead == info.size && sha256Hex.equals(info.sha256, ignoreCase = true)
