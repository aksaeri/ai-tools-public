package com.aksaeri.voicekey

import android.content.Context
import android.os.Handler
import android.os.Looper
import org.json.JSONObject
import java.net.HttpURLConnection
import java.net.URL

/**
 * Answers "would dictation work right now?" by probing `<baseUrl>/healthz` —
 * the same endpoint and JSON shape as SettingsActivity's "Test connection"
 * button, but driven headlessly for the floating mic's connection outline.
 *
 * The state is checked on demand (floating mic shown, tapped, or after a
 * failed transcription) rather than on a timer — see the plan doc for why polling
 * was rejected. That makes result caching the whole design problem: without
 * it, opening and closing the keyboard repeatedly would hammer the tailnet
 * endpoint for no reason. [ConnectivityCache] is that decision in isolation,
 * free of Context and HTTP so it can be tested on the JVM; this object is
 * just the network plumbing around it.
 */
object Connectivity {

    /** The connection state the floating mic's outline shows. */
    enum class Indicator { UNKNOWN, OK, UNREACHABLE }

    private const val TIMEOUT_MS = 3_000
    private const val CACHE_TTL_MS = 30_000L
    private const val FAILURE_TTL_MS = 5_000L

    private val cache = ConnectivityCache(CACHE_TTL_MS, FAILURE_TTL_MS)
    private val main = Handler(Looper.getMainLooper())

    /**
     * Resolves with the current indicator state and, on [Connectivity.Indicator.UNREACHABLE],
     * a human-readable detail string (null on success). Always delivered on
     * the main thread, whether served from cache or a fresh probe, so
     * callers never need to branch on which happened.
     *
     * Never throws: a probe failure — timeout, DNS, malformed reply, a
     * misconfigured endpoint — is reported as [Connectivity.Indicator.UNREACHABLE]
     * with a detail string, never as an exception. An indicator is not worth
     * an accessibility-service crash.
     */
    fun check(context: Context, fresh: Boolean = false, onResult: (Connectivity.Indicator, String?) -> Unit) {
        if (!fresh) cache.get()?.let { (indicator, detail) ->
            deliver(indicator, detail, onResult)
            return
        }

        val base = try {
            TranscribeClient.baseUrl(context)
        } catch (e: Exception) {
            // Reading the configured endpoint failed before we ever touched
            // the network. Same user-visible outcome as an unreachable
            // server: no dictation right now, for this reason.
            deliver(Connectivity.Indicator.UNREACHABLE, e.message ?: e.javaClass.simpleName, onResult)
            return
        }

        Thread {
            val (indicator, detail) = probe(base)
            cache.put(indicator, detail)
            if (indicator == Connectivity.Indicator.OK) lastOkAt = System.currentTimeMillis()
            deliver(indicator, detail, onResult)
        }.start()
    }

    /**
     * A transcription just came back: the server is reachable, whatever the
     * last probe said. Stored so the next [check] needn't probe to learn it.
     */
    fun markReachable() {
        cache.put(Connectivity.Indicator.OK, null)
        lastOkAt = System.currentTimeMillis()
    }

    /** When the server last answered (a probe or a dictation), 0 if never this run. Settings shows it. */
    @Volatile var lastOkAt: Long = 0L
        private set

    private fun deliver(
        indicator: Connectivity.Indicator,
        detail: String?,
        onResult: (Connectivity.Indicator, String?) -> Unit,
    ) {
        main.post { onResult(indicator, detail) }
    }

    private fun probe(base: String): Pair<Connectivity.Indicator, String?> {
        return try {
            val conn = URL("$base/healthz").openConnection() as HttpURLConnection
            conn.requestMethod = "GET"
            conn.connectTimeout = TIMEOUT_MS
            conn.readTimeout = TIMEOUT_MS
            val code = conn.responseCode
            val body = (if (code in 200..299) conn.inputStream else conn.errorStream)
                ?.bufferedReader()?.readText() ?: ""
            conn.disconnect()

            if (code !in 200..299) {
                return Connectivity.Indicator.UNREACHABLE to
                    "HTTP $code: ${body.ifBlank { "(no body)" }}"
            }
            if (JSONObject(body).optBoolean("ok")) {
                Connectivity.Indicator.OK to null
            } else {
                Connectivity.Indicator.UNREACHABLE to "Unexpected reply: $body"
            }
        } catch (e: Exception) {
            Connectivity.Indicator.UNREACHABLE to (e.message ?: e.javaClass.simpleName)
        }
    }
}

/**
 * The staleness decision alone: is a stored result still good enough to
 * reuse, or has it aged past [ttlMs]? [now] is injectable so the 30-second
 * boundary is testable without a real clock or a sleeping test.
 *
 * [get] is read from the main thread; [put] is written from [Connectivity]'s
 * background probe thread. `@Synchronized` is enough here — a cache miss at
 * worst costs one redundant probe, but a torn read (indicator from one
 * result paired with another's detail string) is worth ruling out for free.
 */
class ConnectivityCache(
    private val ttlMs: Long,
    private val failureTtlMs: Long = ttlMs,
    private val now: () -> Long = System::currentTimeMillis,
) {
    private var value: Pair<Connectivity.Indicator, String?>? = null
    private var storedAt = 0L

    /**
     * The cached result, or null if there is none yet or it is stale. A
     * failure goes stale after [failureTtlMs], so a red dot is re-checked
     * soon after the network comes back.
     */
    @Synchronized
    fun get(): Pair<Connectivity.Indicator, String?>? {
        val v = value ?: return null
        val ttl = if (v.first == Connectivity.Indicator.OK) ttlMs else failureTtlMs
        return if (now() - storedAt <= ttl) v else null
    }

    @Synchronized
    fun put(indicator: Connectivity.Indicator, detail: String?) {
        value = indicator to detail
        storedAt = now()
    }
}
