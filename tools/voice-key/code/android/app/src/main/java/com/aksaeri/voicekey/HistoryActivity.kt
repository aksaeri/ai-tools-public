package com.aksaeri.voicekey

import android.app.Activity
import android.os.Bundle
import android.view.Gravity
import android.widget.LinearLayout
import java.io.File
import java.text.SimpleDateFormat
import java.util.Date
import java.util.Locale

/**
 * Every kept dictation (the last 10), newest first, with Copy, or Retry for a
 * failed send whose audio is still kept. Settings shows the newest three and
 * links here (v1.8).
 */
class HistoryActivity : Activity() {
    private lateinit var ui: Cards
    private var list: LinearLayout? = null

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        ui = Cards(this)
        list = ui.card(ui.page("Recent dictations"))
    }

    override fun onResume() {
        super.onResume()
        render()
    }

    private fun render() {
        val card = list ?: return
        card.removeAllViews()
        val entries = DictationHistory.readAll(filesDir).asReversed()
        if (entries.isEmpty()) {
            card.addView(ui.text("Nothing yet.", 14f, Cards.MUTED).apply { setPadding(ui.px(16f), ui.px(8f), ui.px(16f), ui.px(8f)) })
            return
        }
        val fmt = SimpleDateFormat("EEE HH:mm", Locale.getDefault())
        entries.forEachIndexed { i, e ->
            if (i > 0) ui.divider(card)
            val clipThere = File(cacheDir, e.clip).exists()
            card.addView(LinearLayout(this).apply {
                orientation = LinearLayout.HORIZONTAL
                gravity = Gravity.CENTER_VERTICAL
                setPadding(ui.px(16f), ui.px(10f), ui.px(16f), ui.px(10f))
                addView(LinearLayout(this@HistoryActivity).apply {
                    orientation = LinearLayout.VERTICAL
                    addView(ui.text("${fmt.format(Date(e.ts))} · ${statusLabel(e.status)}", 12f, when (e.status) {
                        DictationHistory.Status.HELD -> Cards.HELD
                        DictationHistory.Status.FAILED -> Cards.BAD
                        DictationHistory.Status.SENT -> Cards.MUTED
                    }))
                    addView(ui.text(
                        when {
                            e.text.isNotEmpty() -> e.text
                            e.status == DictationHistory.Status.FAILED ->
                                if (clipThere) "Recording saved, not transcribed yet" else "Audio no longer kept"
                            else -> "(heard nothing)"
                        }, 15f, Cards.INK,
                    ).apply { setTextIsSelectable(true) })
                }, LinearLayout.LayoutParams(0, LinearLayout.LayoutParams.WRAP_CONTENT, 1f).apply { marginEnd = ui.px(12f) })
                when {
                    e.status == DictationHistory.Status.FAILED && clipThere ->
                        addView(ui.pill("Retry").also { b -> b.setOnClickListener { RecentRetry.run(this@HistoryActivity, e, b) { render() } } })
                    e.text.isNotEmpty() -> addView(ui.pill("Copy") { ui.copy("voice-key-dictation", e.text) })
                }
            })
        }
    }

    private fun statusLabel(s: DictationHistory.Status) = when (s) {
        DictationHistory.Status.SENT -> "Sent"
        DictationHistory.Status.HELD -> "Held"
        DictationHistory.Status.FAILED -> "Couldn't send"
    }
}
