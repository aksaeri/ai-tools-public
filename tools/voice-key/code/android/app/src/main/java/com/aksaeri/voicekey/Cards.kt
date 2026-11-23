package com.aksaeri.voicekey

import android.app.Activity
import android.content.ClipData
import android.content.ClipboardManager
import android.content.Context
import android.graphics.Color
import android.graphics.Typeface
import android.graphics.drawable.GradientDrawable
import android.view.Gravity
import android.view.View
import android.widget.Button
import android.widget.LinearLayout
import android.widget.ScrollView
import android.widget.TextView
import android.widget.Toast

/**
 * The small set of views Settings and its sub-screens are built from (v1.8,
 * design/v1.8-mockups/Settings.dc.html): a grey page of white rounded cards,
 * 56 dp rows, pill buttons. Built in code to keep the app dependency-free.
 */
internal class Cards(private val ctx: Activity) {
    private val d = ctx.resources.displayMetrics.density
    fun px(v: Float) = (v * d).toInt()

    /** A scrolling grey page; returns the column to add cards to. */
    fun page(title: String, trailing: String? = null): LinearLayout {
        val col = LinearLayout(ctx).apply {
            orientation = LinearLayout.VERTICAL
            setPadding(0, 0, 0, px(24f))
        }
        col.addView(LinearLayout(ctx).apply {
            orientation = LinearLayout.HORIZONTAL
            gravity = Gravity.CENTER_VERTICAL
            setBackgroundColor(Color.WHITE)
            setPadding(px(20f), 0, px(20f), 0)
            addView(text(title, 22f, INK, bold = true), LinearLayout.LayoutParams(0, LinearLayout.LayoutParams.WRAP_CONTENT, 1f))
            if (trailing != null) addView(text(trailing, 13f, MUTED))
        }, LinearLayout.LayoutParams(LinearLayout.LayoutParams.MATCH_PARENT, px(64f)))
        ctx.setContentView(ScrollView(ctx).apply {
            setBackgroundColor(PAGE)
            addView(col)
        })
        return col
    }

    /** A white card with an optional small heading; returns the card. */
    fun card(parent: LinearLayout, heading: String? = null): LinearLayout {
        val c = LinearLayout(ctx).apply {
            orientation = LinearLayout.VERTICAL
            setPadding(0, px(8f), 0, px(8f))
            background = GradientDrawable().apply { setColor(Color.WHITE); cornerRadius = 16 * d }
        }
        if (heading != null) c.addView(text(heading, 13f, MUTED, bold = true).apply { setPadding(px(16f), px(8f), px(16f), px(8f)) })
        parent.addView(c, LinearLayout.LayoutParams(LinearLayout.LayoutParams.MATCH_PARENT, LinearLayout.LayoutParams.WRAP_CONTENT).apply {
            setMargins(px(12f), px(14f), px(12f), 0)
        })
        return c
    }

    fun text(s: String, size: Float, color: Int, bold: Boolean = false) = TextView(ctx).apply {
        text = s
        textSize = size
        setTextColor(color)
        if (bold) typeface = Typeface.DEFAULT_BOLD
    }

    /** A 56 dp tappable row: a label on the left, a value on the right. */
    fun linkRow(
        card: LinearLayout,
        label: String,
        value: String,
        divider: Boolean,
        labelColor: Int = INK,
        onClick: () -> Unit,
    ): TextView {
        if (divider) divider(card)
        val v = text(value, 14f, MUTED)
        card.addView(LinearLayout(ctx).apply {
            orientation = LinearLayout.HORIZONTAL
            gravity = Gravity.CENTER_VERTICAL
            setPadding(px(16f), 0, px(16f), 0)
            isClickable = true
            background = ctx.obtainStyledAttributes(intArrayOf(android.R.attr.selectableItemBackground)).let {
                val dr = it.getDrawable(0); it.recycle(); dr
            }
            setOnClickListener { onClick() }
            addView(text(label, 16f, labelColor), LinearLayout.LayoutParams(0, LinearLayout.LayoutParams.WRAP_CONTENT, 1f))
            addView(v)
        }, LinearLayout.LayoutParams(LinearLayout.LayoutParams.MATCH_PARENT, px(56f)))
        return v
    }

    fun divider(card: LinearLayout) = card.addView(View(ctx).apply { setBackgroundColor(DIVIDER) },
        LinearLayout.LayoutParams(LinearLayout.LayoutParams.MATCH_PARENT, 1))

    fun pill(label: String, primary: Boolean = false, onClick: () -> Unit = {}) = Button(ctx).apply {
        text = label
        isAllCaps = false
        textSize = 14f
        minHeight = px(48f)
        minimumHeight = px(48f)
        setTextColor(if (primary) Color.WHITE else ACTION)
        background = GradientDrawable().apply {
            cornerRadius = 24 * d
            setColor(if (primary) ACTION else Color.WHITE)
            if (!primary) setStroke(px(1f), OUTLINE)
        }
        setPadding(px(16f), 0, px(16f), 0)
        setOnClickListener { onClick() }
    }

    fun dot(color: Int) = View(ctx).apply {
        background = GradientDrawable().apply { shape = GradientDrawable.OVAL; setColor(color) }
    }

    fun copy(label: String, s: String) {
        val cm = ctx.getSystemService(Context.CLIPBOARD_SERVICE) as ClipboardManager
        cm.setPrimaryClip(ClipData.newPlainText(label, s))
        Toast.makeText(ctx, "Copied", Toast.LENGTH_SHORT).show()
    }

    companion object {
        const val PAGE = 0xFFF3F4F6.toInt()
        const val INK = 0xFF1F1F1F.toInt()
        const val MUTED = 0xFF5F6368.toInt()
        const val ACTION = 0xFF1A73E8.toInt()
        const val OUTLINE = 0xFFC4C7C5.toInt()
        const val DIVIDER = 0xFFEEEEEE.toInt()
        const val OK = 0xFF34A853.toInt()
        const val BAD = 0xFFD93025.toInt()
        const val WAIT = 0xFF9AA0A6.toInt()
        const val HELD = 0xFF8A5300.toInt()
    }
}
