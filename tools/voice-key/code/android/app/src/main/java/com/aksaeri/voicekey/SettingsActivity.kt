package com.aksaeri.voicekey

import android.app.Activity
import android.app.AlertDialog
import android.content.ComponentName
import android.content.Context
import android.content.Intent
import android.media.AudioDeviceInfo
import android.media.AudioManager
import android.net.Uri
import android.os.Build
import android.os.Bundle
import android.provider.Settings
import android.view.Gravity
import android.view.View
import android.widget.Button
import android.widget.EditText
import android.widget.LinearLayout
import android.widget.Switch
import android.widget.TextView
import android.widget.Toast
import java.io.File

/**
 * Voice Key's settings, as cards (v1.8, design/v1.8-mockups/Settings.dc.html,
 * approved by the user 2026-10-24). He opens it to get a recent dictation
 * back or to troubleshoot the connection, so those come first; the full
 * history and the status log moved to their own screens.
 */
class SettingsActivity : Activity() {

    private lateinit var ui: Cards
    private var connDot: View? = null
    private var connTitle: TextView? = null
    private var connSub: TextView? = null
    private var recentCard: LinearLayout? = null
    private var accessValue: TextView? = null
    private var restricted: View? = null
    private var logValue: TextView? = null
    private var micValue: TextView? = null

    /** The update card: checking, available, up to date, failed, or installing. */
    internal var updateCard: LinearLayout? = null

    /** True between handing an APK to Android and coming back to this screen. */
    private var installing = false

    private val prefs get() = getSharedPreferences(TranscribeClient.PREFS, Context.MODE_PRIVATE)

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        ui = Cards(this)
        val version = try { packageManager.getPackageInfo(packageName, 0).versionName } catch (_: Exception) { "?" }
        val page = ui.page("Voice Key", "v$version")

        // ------------------------------------------------------- connection
        val conn = ui.card(page)
        conn.addView(LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
            gravity = Gravity.CENTER_VERTICAL
            setPadding(ui.px(16f), ui.px(8f), ui.px(16f), ui.px(8f))
            connDot = ui.dot(Cards.WAIT)
            addView(connDot, LinearLayout.LayoutParams(ui.px(12f), ui.px(12f)).apply { marginEnd = ui.px(12f) })
            addView(LinearLayout(this@SettingsActivity).apply {
                orientation = LinearLayout.VERTICAL
                connTitle = ui.text("Checking…", 17f, Cards.INK, bold = true)
                connSub = ui.text("", 13f, Cards.MUTED)
                addView(connTitle)
                addView(connSub)
            }, LinearLayout.LayoutParams(0, LinearLayout.LayoutParams.WRAP_CONTENT, 1f))
            addView(ui.pill("Test again") { checkConnection(fresh = true) })
        })

        // ----------------------------------------------------------- update
        updateCard = ui.card(page)
        checkForUpdate()

        // ---------------------------------------------- recent dictations
        recentCard = ui.card(page, "Recent dictations")

        // ------------------------------------------------------ floating mic
        val mic = ui.card(page, "Floating mic")
        mic.addView(switchRow("Show it while I type", null, prefs.getBoolean(PREF_FLOATING_ENABLED, true)) { on ->
            prefs.edit().putBoolean(PREF_FLOATING_ENABLED, on).apply()
            FloatingDictationService.refreshVisibility()
        })
        accessValue = ui.linkRow(mic, "Accessibility permission", "", divider = true) {
            startActivity(Intent(Settings.ACTION_ACCESSIBILITY_SETTINGS))
        }
        // Only while the service is off: once it is on, this is history.
        restricted = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setPadding(ui.px(16f), ui.px(4f), ui.px(16f), ui.px(8f))
            addView(ui.text(
                "If Android says the setting is restricted: open App info, tap ⋮ at the top right, " +
                    "choose \"Allow restricted settings\", then try again.", 13f, Cards.MUTED,
            ))
            addView(ui.pill("App info") {
                startActivity(Intent(Settings.ACTION_APPLICATION_DETAILS_SETTINGS, Uri.fromParts("package", packageName, null)))
            })
        }
        mic.addView(restricted)

        // --------------------------------------------------------- recording
        val rec = ui.card(page, "Recording")
        micValue = ui.linkRow(rec, "Microphone", "", divider = false) { pickMic() }
        ui.divider(rec)
        rec.addView(switchRow("Tidy the text", "Punctuation, paragraphs, filler words",
            prefs.getBoolean(TranscribeClient.KEY_CLEANUP, true)) { on ->
            prefs.edit().putBoolean(TranscribeClient.KEY_CLEANUP, on).apply()
        })

        // --------------------------------------------------- troubleshooting
        val tr = ui.card(page, "Troubleshooting")
        logValue = ui.linkRow(tr, "Status log", "", divider = false) {
            startActivity(Intent(this, LogActivity::class.java))
        }
        ui.linkRow(tr, "Server address", "", divider = true) { editServer() }
    }

    override fun onResume() {
        super.onResume()
        // Refreshed here, not only in onCreate: the switch that matters lives
        // in Android's accessibility screen, and dictations happen elsewhere.
        val on = isFloatingServiceEnabled()
        accessValue?.text = if (on) "On" else "Off"
        accessValue?.setTextColor(if (on) 0xFF188038.toInt() else Cards.BAD)
        restricted?.visibility = if (on) View.GONE else View.VISIBLE
        logValue?.text = "${StatusLog.readAll(filesDir).size} entries"
        micValue?.text = currentMicLabel()
        renderRecent()
        checkConnection(fresh = false)
        // Back from Android's install dialog without updating (cancelled, or
        // it failed): the card mustn't stay on "Installing" with no button.
        if (installing) { installing = false; checkForUpdate() }
    }

    private fun isFloatingServiceEnabled(): Boolean {
        val enabled = Settings.Secure.getString(contentResolver, Settings.Secure.ENABLED_ACCESSIBILITY_SERVICES)
            ?: return false
        val me = ComponentName(this, FloatingDictationService::class.java)
        return enabled.split(':').any { ComponentName.unflattenFromString(it) == me }
    }

    // ------------------------------------------------------------- update

    /** One line of state and at most one button, redrawn on every change. */
    private fun showUpdate(title: String, sub: String?, button: String?, primary: Boolean = false, onClick: () -> Unit = {}) {
        val card = updateCard ?: return
        card.removeAllViews()
        card.addView(LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
            gravity = Gravity.CENTER_VERTICAL
            setPadding(ui.px(16f), ui.px(8f), ui.px(16f), ui.px(8f))
            addView(LinearLayout(this@SettingsActivity).apply {
                orientation = LinearLayout.VERTICAL
                addView(ui.text(title, 17f, Cards.INK, bold = true))
                if (sub != null) addView(ui.text(sub, 13f, Cards.MUTED))
            }, LinearLayout.LayoutParams(0, LinearLayout.LayoutParams.WRAP_CONTENT, 1f).apply { marginEnd = ui.px(12f) })
            if (button != null) addView(ui.pill(button, primary, onClick))
        })
    }

    private fun checkForUpdate() {
        showUpdate("Checking for updates…", null, null)
        Updater.check(this) { r ->
            when (r) {
                is Updater.Check.Available -> showUpdate(
                    "Update available: v${r.info.name}",
                    "From your server. Android will ask to allow installs from Voice Key once, then to confirm.",
                    "Install", primary = true,
                ) { installUpdate(r.info) }
                is Updater.Check.UpToDate -> showUpdate("Up to date", "v${r.name}", "Check again") { checkForUpdate() }
                is Updater.Check.Failed -> showUpdate("Couldn't check for updates", r.reason, "Check again") { checkForUpdate() }
            }
        }
    }

    private fun installUpdate(info: VersionInfo) {
        showUpdate("Downloading…", null, null)
        Updater.install(this, info, progress = { line -> showUpdate(line, null, null) }) { error ->
            if (error == null) {
                installing = true
                showUpdate("Installing v${info.name}", "Confirm in Android's dialog.", null)
            } else {
                showUpdate("Update not installed", error, "Try again", primary = true) { installUpdate(info) }
            }
        }
    }

    // --------------------------------------------------------- connection

    private fun checkConnection(fresh: Boolean) {
        if (fresh) showConnection(Connectivity.Indicator.UNKNOWN, null)
        Connectivity.check(this, fresh) { indicator, detail -> showConnection(indicator, detail) }
    }

    private fun showConnection(indicator: Connectivity.Indicator, detail: String?) {
        val ok = Connectivity.lastOkAt
        val ago = if (ok > 0) (System.currentTimeMillis() - ok) / 1000 else null
        val (title, sub) = connectionSummary(indicator, detail, ago)
        connTitle?.text = title
        connSub?.text = sub
        connSub?.visibility = if (sub.isEmpty()) View.GONE else View.VISIBLE
        (connDot?.background as? android.graphics.drawable.GradientDrawable)?.setColor(
            when (indicator) {
                Connectivity.Indicator.OK -> Cards.OK
                Connectivity.Indicator.UNREACHABLE -> Cards.BAD
                Connectivity.Indicator.UNKNOWN -> Cards.WAIT
            },
        )
    }

    // ------------------------------------------------- recent dictations

    private fun renderRecent() {
        val card = recentCard ?: return
        while (card.childCount > 1) card.removeViewAt(1) // keep the heading
        val history = DictationHistory.readAll(filesDir)
        val rows = panelRows(history, heldClip = null, clipExists = { File(cacheDir, it).exists() },
            now = System.currentTimeMillis())
        if (rows.isEmpty()) {
            card.addView(ui.text("Nothing yet.", 14f, Cards.MUTED).apply { setPadding(ui.px(16f), 0, ui.px(16f), ui.px(8f)) })
            return
        }
        rows.forEachIndexed { i, r ->
            if (i > 0) ui.divider(card)
            card.addView(recentRow(r, history.lastOrNull { it.clip == r.clip }))
        }
        ui.divider(card)
        ui.linkRow(card, "Show all ${history.size}", "", divider = false, labelColor = Cards.ACTION) {
            startActivity(Intent(this, HistoryActivity::class.java))
        }
    }

    private fun recentRow(r: PanelRow, entry: DictationHistory.Entry?): View = LinearLayout(this).apply {
        orientation = LinearLayout.HORIZONTAL
        gravity = Gravity.CENTER_VERTICAL
        minimumHeight = ui.px(56f)
        setPadding(ui.px(16f), ui.px(8f), ui.px(16f), ui.px(8f))
        addView(LinearLayout(this@SettingsActivity).apply {
            orientation = LinearLayout.VERTICAL
            addView(ui.text(r.label, 12f, when (r.kind) {
                RowKind.HELD_NOW, RowKind.HELD_EARLIER -> Cards.HELD
                RowKind.FAILED, RowKind.FAILED_GONE -> Cards.BAD
                RowKind.SENT -> Cards.MUTED
            }))
            addView(ui.text(r.snippet, 15f, if (r.action == RowAction.INSERT) Cards.INK else Cards.MUTED).apply {
                maxLines = 2
                ellipsize = android.text.TextUtils.TruncateAt.END
            })
        }, LinearLayout.LayoutParams(0, LinearLayout.LayoutParams.WRAP_CONTENT, 1f).apply { marginEnd = ui.px(12f) })
        when (r.action) {
            RowAction.INSERT -> addView(ui.pill("Copy") { ui.copy("voice-key-dictation", r.text) })
            RowAction.RETRY -> if (entry != null) addView(ui.pill("Retry").also { b ->
                b.setOnClickListener { RecentRetry.run(this@SettingsActivity, entry, b) { renderRecent() } }
            })
            RowAction.NONE -> {}
        }
    }

    // ------------------------------------------------------------- dialogs

    private fun switchRow(label: String, sub: String?, checked: Boolean, onChange: (Boolean) -> Unit): View =
        LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
            gravity = Gravity.CENTER_VERTICAL
            minimumHeight = ui.px(if (sub == null) 56f else 64f)
            setPadding(ui.px(16f), 0, ui.px(16f), 0)
            addView(LinearLayout(this@SettingsActivity).apply {
                orientation = LinearLayout.VERTICAL
                addView(ui.text(label, 16f, Cards.INK))
                if (sub != null) addView(ui.text(sub, 13f, Cards.MUTED))
            }, LinearLayout.LayoutParams(0, LinearLayout.LayoutParams.WRAP_CONTENT, 1f))
            addView(Switch(this@SettingsActivity).apply {
                isChecked = checked
                contentDescription = label
                setOnCheckedChangeListener { _, on -> onChange(on) }
            })
        }

    private fun externalMics(): List<AudioDeviceInfo> =
        (getSystemService(AUDIO_SERVICE) as AudioManager).getDevices(AudioManager.GET_DEVICES_INPUTS)
            .filter { isExternalMicType(it.type) }

    private fun currentMicLabel(): String {
        val saved = prefs.getInt(TranscribeClient.KEY_MIC_ID, -1)
        val dev = externalMics().firstOrNull { it.id == saved } ?: return "Phone default"
        return micDeviceLabel(dev.type, dev.productName, Build.MODEL)
    }

    /**
     * The phone's own mic (system default) measured cleanest in the June
     * A/B/C comparison, and it's the only distinguishable built-in choice (see
     * isExternalMicType's kdoc), so the only override offered is an external
     * device. A saved device that's unplugged keeps its preference until the
     * user picks something else.
     */
    private fun pickMic() {
        val devices = externalMics()
        if (devices.isEmpty()) {
            Toast.makeText(this, "Using the phone's microphone. Plug in a headset or connect Bluetooth to choose another.",
                Toast.LENGTH_LONG).show()
            return
        }
        val labels = listOf("Phone microphone (default)") + devices.map { micDeviceLabel(it.type, it.productName, Build.MODEL) }
        val saved = prefs.getInt(TranscribeClient.KEY_MIC_ID, -1)
        val current = devices.indexOfFirst { it.id == saved }.let { if (it >= 0) it + 1 else 0 }
        AlertDialog.Builder(this)
            .setTitle("Microphone")
            .setSingleChoiceItems(labels.toTypedArray(), current) { dlg, which ->
                prefs.edit().putInt(TranscribeClient.KEY_MIC_ID, if (which == 0) -1 else devices[which - 1].id).apply()
                micValue?.text = labels[which]
                dlg.dismiss()
            }
            .show()
    }

    private fun editServer() {
        val box = EditText(this).apply {
            setText(prefs.getString(TranscribeClient.KEY_BASE_URL, TranscribeClient.DEFAULT_BASE_URL))
            hint = TranscribeClient.DEFAULT_BASE_URL
            setSingleLine()
        }
        AlertDialog.Builder(this)
            .setTitle("Server address")
            .setView(LinearLayout(this).apply {
                setPadding(ui.px(20f), ui.px(8f), ui.px(20f), 0)
                addView(box, LinearLayout.LayoutParams(LinearLayout.LayoutParams.MATCH_PARENT, LinearLayout.LayoutParams.WRAP_CONTENT))
            })
            .setPositiveButton("Save") { _, _ ->
                prefs.edit().putString(TranscribeClient.KEY_BASE_URL, box.text.toString().trim()).apply()
                checkConnection(fresh = true)
            }
            .setNegativeButton("Cancel", null)
            .show()
    }
}

/**
 * Re-send a failed clip from Settings or the history screen. There is no field
 * to type into here, so the text lands in the list with a Copy button. The
 * floating panel's own Retry, which does insert, is separate.
 */
internal object RecentRetry {
    fun run(activity: Activity, e: DictationHistory.Entry, button: Button, after: () -> Unit) {
        val f = File(activity.cacheDir, e.clip)
        if (!f.exists()) { after(); return }
        button.isEnabled = false
        button.text = "Sending…"
        TranscribeClient.transcribe(activity, f, TranscribeClient.LABEL_SETTINGS_RETRY) { result ->
            activity.runOnUiThread {
                when (result) {
                    is TranscribeClient.Result.Ok -> {
                        DictationHistory.record(activity.filesDir, e.copy(status = DictationHistory.Status.SENT, text = result.text))
                        Toast.makeText(activity, "Sent. Tap Copy to use it.", Toast.LENGTH_SHORT).show()
                        after()
                    }
                    is TranscribeClient.Result.Err -> {
                        button.isEnabled = true
                        button.text = "Retry"
                        Toast.makeText(activity, "Still failing: ${result.message}", Toast.LENGTH_LONG).show()
                    }
                }
            }
        }
    }
}

// ------------------------------------------------------------- pure decisions
//
// The mic-picker judgements worth reading — and testing — in isolation, kept
// free of Context/AudioManager so the JVM unit tests can reach them directly.

/**
 * True for input device types a user can actually tell apart and might
 * genuinely want to pick, i.e. something external.
 *
 * Deliberately excludes `TYPE_BUILTIN_MIC`: a real phone reports several of
 * them (bottom/top/back mic array elements), each with `productName` equal to
 * the phone model, so a list of them is indistinguishable noise — see the
 * Phone X Pro report that motivated this filter, which also surfaced
 * types like `TYPE_BUS`/`TYPE_REMOTE_SUBMIX`/`TYPE_TELEPHONY`/`TYPE_FM_TUNER`
 * (internal audio-routing plumbing, never a real microphone choice). The
 * phone's own mic is already covered by the always-present "default" entry,
 * which is also the option the June A/B/C comparison found best — so
 * excluding built-ins here costs nothing.
 *
 * `TYPE_BLE_HEADSET` is API 31, below this module's minSdk 33, so it is
 * always available.
 */
internal fun isExternalMicType(type: Int): Boolean = when (type) {
    AudioDeviceInfo.TYPE_WIRED_HEADSET,
    AudioDeviceInfo.TYPE_WIRED_HEADPHONES,
    AudioDeviceInfo.TYPE_BLUETOOTH_SCO,
    AudioDeviceInfo.TYPE_BLE_HEADSET,
    AudioDeviceInfo.TYPE_USB_DEVICE,
    AudioDeviceInfo.TYPE_USB_HEADSET,
    AudioDeviceInfo.TYPE_USB_ACCESSORY,
    -> true
    else -> false
}

/** A short, human-readable name for an [isExternalMicType] device type. */
internal fun micTypeLabel(type: Int): String = when (type) {
    AudioDeviceInfo.TYPE_WIRED_HEADSET -> "wired headset"
    AudioDeviceInfo.TYPE_WIRED_HEADPHONES -> "wired headphones"
    AudioDeviceInfo.TYPE_BLUETOOTH_SCO -> "Bluetooth"
    AudioDeviceInfo.TYPE_BLE_HEADSET -> "Bluetooth (LE)"
    AudioDeviceInfo.TYPE_USB_DEVICE -> "USB"
    AudioDeviceInfo.TYPE_USB_HEADSET -> "USB headset"
    AudioDeviceInfo.TYPE_USB_ACCESSORY -> "USB accessory"
    else -> "device" // unreachable once filtered by isExternalMicType
}

/**
 * The picker label for a device: its type, plus " — productName" only when
 * that name actually says something — non-blank and not just the phone model
 * again. `productName` mirrors `deviceModel` for built-ins and often for
 * wired accessories too (see [isExternalMicType]); it is genuinely
 * informative for the case this exists for, a paired Bluetooth headset's own
 * name.
 */
internal fun micDeviceLabel(type: Int, productName: CharSequence?, deviceModel: String): String {
    val base = micTypeLabel(type)
    val name = productName?.toString()?.trim()
    return if (!name.isNullOrBlank() && name != deviceModel) "$base — $name" else base
}
