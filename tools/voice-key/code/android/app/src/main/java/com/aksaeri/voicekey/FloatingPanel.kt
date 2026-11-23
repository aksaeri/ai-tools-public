package com.aksaeri.voicekey

import android.content.Context
import android.graphics.Color
import android.graphics.Typeface
import android.graphics.drawable.GradientDrawable
import android.text.TextUtils
import android.view.Gravity
import android.view.View
import android.widget.Button
import android.widget.ImageButton
import android.widget.LinearLayout
import android.widget.ScrollView
import android.widget.TextView

/**
 * The long-press panel (v1.8): the last three dictations over the keyboard's
 * area, so the field and the conversation above stay in view. Rows come from
 * [panelRows]; every decision is made there, this only draws them. See
 * design/v1.8-mockups/Menu.dc.html.
 */
internal class FloatingPanel(
    context: Context,
    rows: List<PanelRow>,
    onRow: (PanelRow) -> Unit,
    onNewRecording: () -> Unit,
    onSettings: () -> Unit,
    onClose: () -> Unit,
) : LinearLayout(context) {

    private val d = resources.displayMetrics.density
    private fun px(v: Float) = (v * d).toInt()

    init {
        orientation = VERTICAL
        setBackgroundColor(Color.WHITE)
        elevation = 8 * d

        addView(LinearLayout(context).apply {
            orientation = HORIZONTAL
            gravity = Gravity.CENTER_VERTICAL
            setPadding(px(16f), 0, px(4f), 0)
            addView(TextView(context).apply {
                text = "Recent dictations"
                textSize = 13f
                setTextColor(MUTED)
                typeface = Typeface.DEFAULT_BOLD
            }, LayoutParams(0, LayoutParams.WRAP_CONTENT, 1f))
            addView(ImageButton(context).apply {
                setImageResource(android.R.drawable.ic_menu_close_clear_cancel)
                setBackgroundColor(Color.TRANSPARENT)
                contentDescription = "Close"
                setOnClickListener { onClose() }
            }, LayoutParams(px(48f), px(48f)))
        }, LayoutParams(LayoutParams.MATCH_PARENT, px(36f)))

        // The rows scroll inside whatever height the keyboard leaves after the
        // header and buttons, so the buttons are never cut off on a short
        // keyboard (final review, 2026-10-24).
        val list = LinearLayout(context).apply { orientation = VERTICAL }
        addView(ScrollView(context).apply { addView(list) }, LayoutParams(LayoutParams.MATCH_PARENT, 0, 1f))
        if (rows.isEmpty()) {
            list.addView(TextView(context).apply {
                text = "No dictations yet"
                textSize = 15f
                setTextColor(MUTED)
                setPadding(px(16f), px(12f), px(16f), px(12f))
            })
        }
        rows.forEachIndexed { i, r ->
            if (i > 0) list.addView(View(context).apply { setBackgroundColor(DIVIDER) }, LayoutParams(LayoutParams.MATCH_PARENT, 1))
            list.addView(row(r, onRow), LayoutParams(LayoutParams.MATCH_PARENT, px(64f)))
        }

        addView(LinearLayout(context).apply {
            orientation = HORIZONTAL
            setPadding(px(12f), px(6f), px(12f), px(6f))
            addView(pill("New recording", onNewRecording), LayoutParams(0, px(44f), 1f).apply { marginEnd = px(8f) })
            addView(pill("Settings", onSettings), LayoutParams(0, px(44f), 1f))
        }, LayoutParams(LayoutParams.MATCH_PARENT, LayoutParams.WRAP_CONTENT))
    }

    private fun row(r: PanelRow, onRow: (PanelRow) -> Unit): View = LinearLayout(context).apply {
        orientation = HORIZONTAL
        gravity = Gravity.CENTER_VERTICAL
        setPadding(px(16f), 0, px(16f), 0)
        setBackgroundColor(if (r.kind == RowKind.HELD_NOW) HELD_TINT else Color.WHITE)
        addView(View(context).apply {
            background = GradientDrawable().apply { shape = GradientDrawable.OVAL; setColor(dotColor(r.kind)) }
        }, LayoutParams(px(10f), px(10f)).apply { marginEnd = px(12f) })
        addView(LinearLayout(context).apply {
            orientation = VERTICAL
            addView(TextView(context).apply {
                text = r.label
                textSize = 12f
                setTextColor(labelColor(r.kind))
            })
            addView(TextView(context).apply {
                text = r.snippet
                textSize = 15f
                setTextColor(if (r.action == RowAction.INSERT) INK else MUTED)
                maxLines = 1
                ellipsize = TextUtils.TruncateAt.END
            })
        }, LayoutParams(0, LayoutParams.WRAP_CONTENT, 1f))
        val action = when (r.action) {
            RowAction.INSERT -> "Insert"
            RowAction.RETRY -> "Retry"
            RowAction.NONE -> null
        }
        if (action != null) {
            addView(TextView(context).apply {
                text = action
                textSize = 14f
                typeface = Typeface.DEFAULT_BOLD
                setTextColor(ACTION)
                setPadding(px(12f), 0, 0, 0)
            })
            isClickable = true
            contentDescription = "$action: ${r.label}. ${r.snippet}"
            setOnClickListener { onRow(r) }
        }
    }

    private fun pill(label: String, onClick: () -> Unit) = Button(context).apply {
        text = label
        isAllCaps = false
        textSize = 15f
        setTextColor(INK)
        background = GradientDrawable().apply {
            cornerRadius = 24 * d
            setColor(Color.WHITE)
            setStroke(px(1f), OUTLINE)
        }
        setOnClickListener { onClick() }
    }

    private fun dotColor(k: RowKind) = when (k) {
        RowKind.HELD_NOW, RowKind.HELD_EARLIER -> 0xFFF9AB00.toInt()
        RowKind.SENT -> 0xFF34A853.toInt()
        RowKind.FAILED -> 0xFFD93025.toInt()
        RowKind.FAILED_GONE -> 0xFF9AA0A6.toInt()
    }

    private fun labelColor(k: RowKind) = when (k) {
        RowKind.HELD_NOW, RowKind.HELD_EARLIER -> 0xFF8A5300.toInt()
        RowKind.FAILED, RowKind.FAILED_GONE -> 0xFFA50E0E.toInt()
        RowKind.SENT -> MUTED
    }

    private companion object {
        const val INK = 0xFF1F1F1F.toInt()
        const val MUTED = 0xFF5F6368.toInt()
        const val ACTION = 0xFF1A73E8.toInt()
        const val HELD_TINT = 0xFFFEF7E0.toInt()
        const val DIVIDER = 0xFFEEEEEE.toInt()
        const val OUTLINE = 0xFFC4C7C5.toInt()
    }
}
