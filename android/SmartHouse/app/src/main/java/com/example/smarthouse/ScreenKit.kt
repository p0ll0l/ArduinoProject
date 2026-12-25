package com.example.smarthouse

import android.content.Context
import android.content.res.ColorStateList
import android.graphics.Color
import android.graphics.Typeface
import android.graphics.drawable.RippleDrawable
import android.util.TypedValue
import android.view.Gravity
import android.view.View
import android.widget.*

open class ScreenKit(val ctx: Context) {
    fun dp(size: Int) = ctx.dp(size)

    fun col() = LinearLayout(ctx).apply { orientation = LinearLayout.VERTICAL }

    fun row() =
        LinearLayout(ctx).apply {
            orientation = LinearLayout.HORIZONTAL
            gravity = Gravity.CENTER_VERTICAL
        }

    fun label(value: String, size: Float, tint: Int = ink, weight: Boolean = false) =
        TextView(ctx).apply {
            text = value
            setTextSize(TypedValue.COMPLEX_UNIT_SP, size)
            setTextColor(tint)
            typeface =
                Typeface.create(if (weight) "sans-serif-medium" else "sans-serif", Typeface.NORMAL)
            includeFontPadding = false
            gravity = Gravity.CENTER_VERTICAL
        }

    fun small(value: String, tint: Int = muted) =
        label(value, 10.5f, tint, true).apply { letterSpacing = .12f }

    fun serif(value: String, size: Float, tint: Int = ink) =
        label(value, size, tint).apply { typeface = Typeface.create("serif", Typeface.NORMAL) }

    fun View.pad(h: Int, v: Int = h) {
        setPadding(dp(h), dp(v), dp(h), dp(v))
    }

    fun LinearLayout.put(v: View, w: Int = -1, h: Int = -2, weight: Float = 0f) {
        addView(
            v,
            LinearLayout.LayoutParams(if (w < 0) w else dp(w), if (h < 0) h else dp(h), weight),
        )
    }

    fun LinearLayout.gap(n: Int) {
        if (orientation == LinearLayout.HORIZONTAL) put(Space(ctx), n, 1) else put(Space(ctx), 1, n)
    }

    fun LinearLayout.rule() {
        put(View(ctx).apply { setBackgroundColor(line) }, -1, 1)
    }

    fun panel(fill: Int = Color.WHITE, radius: Int = 20, edge: Int? = line) =
        col().apply {
            background = box(ctx, fill, radius, edge)
            pad(16)
        }

    fun action(text: String, fill: Int = pine, tint: Int = Color.WHITE, click: () -> Unit) =
        Button(ctx).apply {
            this.text = text
            isAllCaps = false
            letterSpacing = .01f
            minHeight = dp(48)
            minimumHeight = dp(48)
            setTextColor(tint)
            textSize = 15f
            typeface = Typeface.create("sans-serif-medium", Typeface.NORMAL)
            stateListAnimator = null
            background =
                RippleDrawable(ColorStateList.valueOf(0x22777777), box(ctx, fill, 14), null)
            setPadding(dp(10), dp(8), dp(10), dp(8))
            setOnClickListener { click() }
        }

    fun icon(which: String, tint: Int, fill: Int, size: Int = 19, radius: Int = 11) =
        FrameLayout(ctx).apply {
            background = box(ctx, fill, radius)
            addView(
                Glyph(ctx, which, tint),
                FrameLayout.LayoutParams(dp(size), dp(size), Gravity.CENTER),
            )
        }

    fun pill(text: String, fill: Int, tint: Int) =
        label(text, 11.5f, tint, true).apply {
            background = box(ctx, fill, 30)
            pad(10, 5)
        }

    fun tabs(options: List<String>, index: Int, select: (Int) -> Unit) =
        row().apply {
            background = box(ctx, color("#E8ECE3"), 14)
            pad(3)
            options.forEachIndexed { n, name ->
                val chosen = n == index
                val b =
                    action(
                        name,
                        if (chosen) Color.WHITE else Color.TRANSPARENT,
                        if (chosen) pine else muted,
                    ) {
                        select(n)
                    }
                b.textSize = 14f
                b.isSelected = chosen
                put(b, 0, 46, 1f)
            }
        }

    fun brand() =
        row().apply {
            val badge =
                ImageView(ctx).apply {
                    setImageResource(R.drawable.brand_icon)
                    importantForAccessibility = View.IMPORTANT_FOR_ACCESSIBILITY_NO
                }
            put(badge, 33, 33)
            gap(8)
            put(serif(ctx.getString(R.string.app_name), 26f), -2, -2)
        }

    fun hero(title: String, eyebrow: String, foot: String) =
        FrameLayout(ctx).apply {
            background = box(ctx, pine, 22)
            clipToOutline = true
            val art = HouseDrawing(ctx)
            addView(
                art,
                FrameLayout.LayoutParams(dp(177), dp(125), Gravity.END or Gravity.BOTTOM).apply {
                    rightMargin = dp(0)
                },
            )
            val copy =
                col().apply {
                    setPadding(dp(18), dp(18), 0, dp(16))
                    put(small(eyebrow, color("#C2D5BE")), -2)
                    gap(7)
                    put(serif(title, 30f, color("#FAF8E9")), -2)
                    gap(12)
                    put(pill(foot, color("#DCEACF"), color("#244C39")), -2)
                }
            addView(
                copy,
                FrameLayout.LayoutParams(-2, -2, Gravity.START or Gravity.CENTER_VERTICAL),
            )
        }

    fun equipmentRow(glyph: String, title: String, body: String, right: View? = null) =
        row().apply {
            put(icon(glyph, pine, sage), 38, 38)
            gap(12)
            put(
                col().apply {
                    put(label(title, 15f, ink, true))
                    gap(4)
                    put(label(body, 12.5f, muted))
                },
                0,
                -2,
                1f,
            )
            if (right != null) {
                gap(6)
                put(right, -2, -2)
            }
        }
}
