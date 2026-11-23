package com.aksaeri.voicekey

import android.content.Context
import org.json.JSONObject
import java.io.File
import java.net.HttpURLConnection
import java.net.URL

/**
 * Talks to the voice-notes server: POST <base>/transcribe with the raw m4a
 * body. The server owns the Groq key; this app never sees it. Response JSON
 * has {raw, cleaned}; we prefer `cleaned` (the server's dictation-cleanup
 * pass) unless the user disabled it in settings, which maps to ?raw=1 and
 * skips the LLM call entirely. When cleanup is enabled we send ?fmt=1, which
 * additionally turns on dictated formatting commands ("new paragraph",
 * "comma", "full stop", ...) on top of cleanup; there is no query that
 * enables cleanup while leaving formatting off.
 */
object TranscribeClient {

    const val PREFS = "voicekey"
    const val KEY_BASE_URL = "base_url"
    const val KEY_CLEANUP = "cleanup"
    // AudioDeviceInfo.getId() of the preferred input device; -1 means "system
    // default", which is the phone's own bottom mic (see DictationEngine).
    const val KEY_MIC_ID = "mic_id"
    const val DEFAULT_BASE_URL = "https://your-server.example/voice"

    sealed class Result {
        data class Ok(val text: String) : Result()
        data class Err(val message: String) : Result()
    }

    fun baseUrl(ctx: Context): String =
        ctx.getSharedPreferences(PREFS, Context.MODE_PRIVATE)
            .getString(KEY_BASE_URL, DEFAULT_BASE_URL)!!.trimEnd('/')

    fun cleanupEnabled(ctx: Context): Boolean =
        ctx.getSharedPreferences(PREFS, Context.MODE_PRIVATE)
            .getBoolean(KEY_CLEANUP, true)

    /** The label the server records per clip; which surface the audio came from. */
    const val LABEL_FLOATING = "voice-key float"
    const val LABEL_SETTINGS_RETRY = "voice-key retry"

    fun transcribe(ctx: Context, audio: File, label: String, done: (Result) -> Unit) {
        Thread {
            done(doRequest(ctx, audio, label))
        }.start()
    }

    private fun doRequest(ctx: Context, audio: File, label: String): Result {
        // raw=1 skips the LLM entirely, so formatting cannot apply alongside it.
        val qs = if (cleanupEnabled(ctx)) "?fmt=1" else "?raw=1"
        val url = "${baseUrl(ctx)}/transcribe$qs"
        return try {
            val conn = URL(url).openConnection() as HttpURLConnection
            conn.requestMethod = "POST"
            conn.doOutput = true
            conn.connectTimeout = 10_000
            conn.readTimeout = 120_000
            conn.setRequestProperty("Content-Type", "audio/mp4")
            conn.setRequestProperty(
                "X-Device-Info",
                java.net.URLEncoder.encode("{\"label\":\"$label\"}", "UTF-8"),
            )
            conn.setFixedLengthStreamingMode(audio.length())
            audio.inputStream().use { it.copyTo(conn.outputStream) }
            conn.outputStream.close()

            val code = conn.responseCode
            val body = (if (code in 200..299) conn.inputStream else conn.errorStream)
                ?.bufferedReader()?.readText() ?: ""
            conn.disconnect()

            if (code !in 200..299) {
                val msg = try { JSONObject(body).optString("error", body) } catch (_: Exception) { body }
                return Result.Err("HTTP $code: ${msg.ifBlank { "(no body)" }}")
            }
            val json = JSONObject(body)
            val cleaned = json.optString("cleaned", "")
            val raw = json.optString("raw", "")
            Result.Ok(if (cleaned.isNotBlank()) cleaned else raw)
        } catch (e: Exception) {
            Result.Err(e.message ?: e.javaClass.simpleName)
        }
    }
}
