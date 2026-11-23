package com.aksaeri.voicekey

import android.app.Activity
import android.app.PendingIntent
import android.content.Context
import android.content.Intent
import android.content.pm.PackageInstaller
import android.net.Uri
import android.os.Handler
import android.os.Looper
import android.provider.Settings
import java.io.File
import java.net.HttpURLConnection
import java.net.URL
import java.security.MessageDigest

/**
 * Update from Settings (v1.8): read the server's version file, download the
 * APK over the private network, check its size and hash, and hand it to
 * Android's package installer, which asks the user to confirm. Decisions live
 * in UpdateRules.kt.
 */
internal object Updater {

    sealed class Check {
        data class Available(val info: VersionInfo) : Check()
        data class UpToDate(val name: String) : Check()
        data class Failed(val reason: String) : Check()
    }

    private val main = Handler(Looper.getMainLooper())

    fun localCode(ctx: Context): Long =
        ctx.packageManager.getPackageInfo(ctx.packageName, 0).longVersionCode

    fun localName(ctx: Context): String =
        ctx.packageManager.getPackageInfo(ctx.packageName, 0).versionName ?: "?"

    /** Never throws; the result arrives on the main thread. */
    fun check(ctx: Context, cb: (Check) -> Unit) {
        val url = versionJsonUrl(TranscribeClient.baseUrl(ctx))
        if (url == null) {
            main.post { cb(Check.Failed("server address isn't a URL")) }
            return
        }
        Thread {
            val result = try {
                val conn = URL(url).openConnection() as HttpURLConnection
                conn.connectTimeout = 10_000
                conn.readTimeout = 10_000
                val code = conn.responseCode
                if (code !in 200..299) {
                    Check.Failed("HTTP $code")
                } else {
                    val info = parseVersionInfo(conn.inputStream.bufferedReader().readText())
                    when {
                        info == null -> Check.Failed("unreadable version file")
                        isNewer(info.code, localCode(ctx).toInt()) -> Check.Available(info)
                        else -> Check.UpToDate(localName(ctx))
                    }
                }.also { conn.disconnect() }
            } catch (e: Exception) {
                Check.Failed(e.message ?: e.javaClass.simpleName)
            }
            main.post { cb(result) }
        }.start()
    }

    /**
     * Download and install [info]. [progress] gets a short status line;
     * [done] gets null once Android's installer has taken over, or a reason.
     */
    fun install(activity: Activity, info: VersionInfo, progress: (String) -> Unit, done: (String?) -> Unit) {
        if (!activity.packageManager.canRequestPackageInstalls()) {
            activity.startActivity(
                Intent(Settings.ACTION_MANAGE_UNKNOWN_APP_SOURCES, Uri.parse("package:${activity.packageName}")),
            )
            done("Allow installs from Voice Key, then tap Install again")
            return
        }
        val url = apkUrl(TranscribeClient.baseUrl(activity)) ?: return done("server address isn't a URL")
        val file = File(activity.cacheDir, "update-${info.code}.apk")
        Thread {
            val error = try {
                download(url, file, info) { pct -> main.post { progress("Downloading… $pct%") } }
                    ?: commit(activity, file, info).let { null }
            } catch (e: Exception) {
                e.message ?: e.javaClass.simpleName
            } finally {
                file.delete()
            }
            main.post { done(error) }
        }.start()
    }

    /** Null when [file] now holds exactly the APK [info] describes; else why not. */
    private fun download(url: String, file: File, info: VersionInfo, pct: (Int) -> Unit): String? {
        val conn = URL(url).openConnection() as HttpURLConnection
        conn.connectTimeout = 10_000
        conn.readTimeout = 30_000
        if (conn.responseCode !in 200..299) return "download failed: HTTP ${conn.responseCode}"
        val md = MessageDigest.getInstance("SHA-256")
        var read = 0L
        var lastPct = -1
        conn.inputStream.use { input ->
            file.outputStream().use { out ->
                val buf = ByteArray(64 * 1024)
                while (true) {
                    val n = input.read(buf)
                    if (n < 0) break
                    out.write(buf, 0, n)
                    md.update(buf, 0, n)
                    read += n
                    val p = if (info.size > 0) (read * 100 / info.size).toInt() else 0
                    if (p != lastPct) { lastPct = p; pct(p) }
                }
            }
        }
        conn.disconnect()
        val hex = md.digest().joinToString("") { "%02x".format(it) }
        return if (verifyDownload(read, hex, info)) null else "download didn't match the server's version file; try again"
    }

    private fun commit(ctx: Context, file: File, info: VersionInfo) {
        val installer = ctx.packageManager.packageInstaller
        val params = PackageInstaller.SessionParams(PackageInstaller.SessionParams.MODE_FULL_INSTALL)
        params.setSize(info.size)
        val id = installer.createSession(params)
        installer.openSession(id).use { session ->
            session.openWrite("voice-key.apk", 0, info.size).use { out ->
                file.inputStream().use { it.copyTo(out) }
                session.fsync(out)
            }
            val intent = Intent(ctx, UpdateReceiver::class.java)
            val pending = PendingIntent.getBroadcast(
                ctx, id, intent, PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_MUTABLE,
            )
            session.commit(pending.intentSender)
        }
    }
}
