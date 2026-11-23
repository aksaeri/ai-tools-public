package com.aksaeri.voicekey

import android.app.Activity
import android.graphics.Typeface
import android.os.Bundle

/**
 * The status log: the full text of everything the disc's status line has
 * said, newest first. "Copy" exists because the actual workflow is pasting it
 * into a Claude session. Its own screen since v1.8.
 */
class LogActivity : Activity() {
    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        val ui = Cards(this)
        val card = ui.card(ui.page("Status log"))
        val rendered = StatusLog.render(StatusLog.readAll(filesDir))
        card.addView(ui.pill("Copy status log") { ui.copy("voice-key-status-log", rendered) }.also {
            it.layoutParams = android.widget.LinearLayout.LayoutParams(
                android.widget.LinearLayout.LayoutParams.WRAP_CONTENT, ui.px(48f),
            ).apply { setMargins(ui.px(16f), ui.px(4f), ui.px(16f), ui.px(8f)) }
        })
        card.addView(ui.text(rendered.ifBlank { "Nothing logged yet." }, 12f, Cards.INK).apply {
            typeface = Typeface.MONOSPACE
            setTextIsSelectable(true)
            setPadding(ui.px(16f), 0, ui.px(16f), ui.px(8f))
        })
    }
}
