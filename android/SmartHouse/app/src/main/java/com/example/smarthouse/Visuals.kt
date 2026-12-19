package com.example.smarthouse

import android.content.Context
import android.graphics.*
import android.graphics.drawable.GradientDrawable
import android.view.MotionEvent
import android.view.View
import java.text.SimpleDateFormat
import java.util.Date
import java.util.Locale
import kotlin.math.*

val RU = Locale.forLanguageTag("ru-RU")

fun color(hex: String) = Color.parseColor(hex)

val paper = color("#F7F7F1")
val ink = color("#1A3029")
val muted = color("#566860")
val pine = color("#205442")
val sage = color("#E2EBDF")
val line = color("#DCE3D9")
val terra = color("#A14828")
val lake = color("#24677A")

fun Context.dp(value: Int) = (value * resources.displayMetrics.density).roundToInt()

fun box(ctx: Context, fill: Int, radius: Int, edge: Int? = null) =
    GradientDrawable().apply {
        setColor(fill)
        cornerRadius = ctx.dp(radius).toFloat()
        if (edge != null) setStroke(ctx.dp(1), edge)
    }

fun number(value: Double?) = value?.let { String.format(RU, "%.1f", it) } ?: "—"

fun dateText(time: Long, pattern: String) = SimpleDateFormat(pattern, RU).format(Date(time))

class Glyph(ctx: Context, private val shape: String, private val tint: Int) : View(ctx) {
    private val p =
        Paint(Paint.ANTI_ALIAS_FLAG).apply {
            color = tint
            strokeWidth = 1.65f
            style = Paint.Style.STROKE
            strokeCap = Paint.Cap.ROUND
            strokeJoin = Paint.Join.ROUND
        }

    private fun path(c: Canvas, vararg coords: Int) {
        val a =
            Path().apply {
                moveTo(coords[0].toFloat(), coords[1].toFloat())
                for (i in 2 until coords.size step 2) lineTo(
                    coords[i].toFloat(),
                    coords[i + 1].toFloat(),
                )
            }
        c.drawPath(a, p)
    }

    override fun onDraw(c: Canvas) {
        c.save()
        c.scale(width / 24f, height / 24f)
        when (shape) {
            "home" -> {
                path(c, 2, 12, 12, 3, 22, 12)
                path(c, 5, 11, 5, 21, 19, 21, 19, 11)
                path(c, 10, 20, 10, 14, 14, 14, 14, 20)
            }
            "chart" -> {
                c.drawRoundRect(3f, 3f, 21f, 21f, 4f, 4f, p)
                path(c, 6, 16, 10, 11, 13, 13, 18, 7)
            }
            "chip" -> {
                c.drawRoundRect(5f, 5f, 19f, 19f, 2f, 2f, p)
                c.drawRect(9f, 9f, 15f, 15f, p)
                for (v in listOf(9, 15)) {
                    path(c, v, 2, v, 5)
                    path(c, v, 19, v, 22)
                    path(c, 2, v, 5, v)
                    path(c, 19, v, 22, v)
                }
            }
            "temp" -> {
                val a =
                    Path().apply {
                        moveTo(9f, 14f)
                        lineTo(9f, 5f)
                        cubicTo(9f, 1f, 15f, 1f, 15f, 5f)
                        lineTo(15f, 14f)
                        cubicTo(21f, 21f, 11f, 26f, 8f, 19f)
                        quadTo(7f, 16f, 9f, 14f)
                    }
                c.drawPath(a, p)
                path(c, 12, 9, 12, 17)
                c.drawCircle(12f, 18f, 1.4f, p)
            }
            "drop" -> {
                val a =
                    Path().apply {
                        moveTo(12f, 2f)
                        cubicTo(10f, 6f, 5f, 11f, 5f, 15f)
                        cubicTo(5f, 24f, 19f, 24f, 19f, 15f)
                        cubicTo(19f, 11f, 14f, 5f, 12f, 2f)
                        close()
                    }
                c.drawPath(a, p)
                c.drawArc(8f, 12f, 15f, 19f, 90f, 75f, false, p)
            }
            "wave" -> path(c, 2, 13, 6, 13, 9, 5, 13, 19, 16, 10, 18, 13, 22, 13)
            "bolt" -> path(c, 14, 2, 5, 14, 11, 14, 10, 22, 20, 10, 13, 10, 14, 2)
            "user" -> {
                c.drawCircle(12f, 8f, 3.5f, p)
                c.drawArc(4f, 14f, 20f, 25f, 185f, 170f, false, p)
            }
            "clock" -> {
                c.drawCircle(12f, 12f, 9f, p)
                path(c, 12, 7, 12, 12, 15, 14)
            }
            "arrow" -> path(c, 9, 5, 16, 12, 9, 19)
            "eye" -> {
                val a =
                    Path().apply {
                        moveTo(2f, 12f)
                        quadTo(12f, -1f, 22f, 12f)
                        quadTo(12f, 25f, 2f, 12f)
                    }
                c.drawPath(a, p)
                c.drawCircle(12f, 12f, 3f, p)
            }
            "leaf" -> {
                val a =
                    Path().apply {
                        moveTo(4f, 18f)
                        quadTo(3f, 5f, 20f, 3f)
                        quadTo(21f, 20f, 6f, 19f)
                    }
                c.drawPath(a, p)
                path(c, 4, 21, 14, 10)
            }
        }
        c.restore()
    }
}

/** A small architectural drawing used across the home and welcome screens. */
class HouseDrawing(ctx: Context) : View(ctx) {
    private val paint = Paint(Paint.ANTI_ALIAS_FLAG)

    override fun onDraw(c: Canvas) {
        val scale = min(width / 200f, height / 140f)
        c.save()
        c.translate(width - 200f * scale, (height - 140f * scale) / 2)
        c.scale(scale, scale)
        val pale = color("#BDCEA1")
        val dark = color("#244D3D")
        val shade = color("#78967A")
        fun poly(fill: Int, vararg v: Float) {
            val s =
                Path().apply {
                    moveTo(v[0], v[1])
                    for (i in 2 until v.size step 2) lineTo(v[i], v[i + 1])
                    close()
                }
            paint.style = Paint.Style.FILL
            paint.color = fill
            c.drawPath(s, paint)
        }
        fun stroke(t: Int, w: Float, vararg v: Float) {
            val s =
                Path().apply {
                    moveTo(v[0], v[1])
                    for (i in 2 until v.size step 2) lineTo(v[i], v[i + 1])
                }
            paint.style = Paint.Style.STROKE
            paint.color = t
            paint.strokeWidth = w
            c.drawPath(s, paint)
        }
        paint.style = Paint.Style.FILL
        paint.color = color("#E4B67F")
        c.drawCircle(147f, 32f, 19f, paint)
        for (i in 0..4) {
            val yy = i * 4f
            stroke(
                color("#547563"),
                0.8f,
                2f,
                105f + yy,
                31f,
                92f + yy,
                56f,
                94f + yy,
                80f,
                82f + yy,
                126f,
                82f + yy,
                162f,
                65f + yy,
                201f,
                73f + yy,
            )
        }
        fun tree(x: Float, y: Float, h: Float) {
            stroke(shade, 1.1f, x, y, x, y - h)
            for (i in 1..5) {
                val dy = h * i / 6
                stroke(
                    shade,
                    1.1f,
                    x - dy * .24f,
                    y - h + dy + 2,
                    x,
                    y - h + dy * .64f,
                    x + dy * .24f,
                    y - h + dy + 2,
                )
            }
        }
        tree(29f, 101f, 34f)
        tree(16f, 105f, 24f)
        tree(176f, 96f, 44f)
        tree(187f, 98f, 32f)
        poly(color("#73896A"), 41f, 105f, 93f, 94f, 168f, 109f, 116f, 124f)
        poly(pale, 48f, 74f, 72f, 47f, 97f, 77f, 97f, 112f, 48f, 102f)
        poly(color("#91A785"), 97f, 77f, 151f, 64f, 151f, 99f, 97f, 112f)
        for (i in 0..6) {
            val x = 102f + i * 7f
            val rise = (x - 97f) * .24f
            stroke(shade, .8f, x, 78f - rise, x, 109f - rise)
        }
        poly(dark, 44f, 75f, 71f, 41f, 101f, 76f, 97f, 80f, 72f, 50f, 49f, 77f)
        poly(color("#6B8C72"), 71f, 41f, 127f, 29f, 157f, 63f, 101f, 76f)
        stroke(pale, 1.1f, 44f, 75f, 71f, 41f, 127f, 29f, 157f, 63f, 101f, 76f, 71f, 41f)
        for (i in 1..7) {
            val x = 71f + i * 7
            val y = 41f - i * 1.5f
            stroke(dark, .8f, x, y, x + 30, y + 34)
        }
        poly(dark, 58f, 78f, 72f, 81f, 72f, 94f, 58f, 91f)
        stroke(pale, .9f, 65f, 80f, 65f, 93f)
        poly(dark, 78f, 81f, 89f, 83f, 89f, 109f, 78f, 107f)
        poly(dark, 107f, 82f, 139f, 74f, 139f, 89f, 107f, 97f)
        for (i in 1..3) {
            val x = 107f + i * 8
            val y = 82f - i * 2
            stroke(pale, .9f, x, y, x, y + 15)
        }
        stroke(pale, 1f, 97f, 112f, 151f, 99f)
        stroke(pale, .8f, 39f, 108f, 93f, 121f, 121f, 115f)
        c.restore()
    }
}

class Plot(ctx: Context) : View(ctx) {
    var metric = Metric.TEMP
    var period = Period.DAY_VIEW
    var summary: Summary? = null
    private var cursor: Int? = null
    var onSelect: ((Int?) -> Unit)? = null
    private val p = Paint(Paint.ANTI_ALIAS_FLAG)
    private val d = resources.displayMetrics.density

    override fun onDraw(c: Canvas) {
        val s = summary ?: return
        val values = s.buckets.filterNotNull()
        if (values.isEmpty()) return
        val accent = if (metric == Metric.TEMP) terra else lake
        val left = 35 * d
        val right = width - 9 * d
        val top = 14 * d
        val bottom = height - 27 * d
        val low = floor(values.min() - 0.3)
        val high = ceil(values.max() + 0.3)
        fun y(v: Double) = bottom - ((v - low) / (high - low)).toFloat() * (bottom - top)
        fun x(i: Int) = left + (i + .5f) / s.buckets.size * (right - left)
        p.typeface = Typeface.create("sans-serif", Typeface.NORMAL)
        p.textSize = 10 * d
        for (i in 0..3) {
            val value = low + (high - low) * i / 3
            p.style = Paint.Style.STROKE
            p.color = line
            p.strokeWidth = d * .8f
            c.drawLine(left, y(value), right, y(value), p)
            p.style = Paint.Style.FILL
            p.color = muted
            p.textAlign = Paint.Align.LEFT
            c.drawText(String.format(RU, "%.1f", value), 0f, y(value) + 3 * d, p)
        }
        var i = 0
        while (i < s.buckets.size) {
            if (s.buckets[i] == null) {
                i++
                continue
            }
            val begin = i
            val path = Path()
            path.moveTo(x(i), y(s.buckets[i]!!))
            while (i + 1 < s.buckets.size && s.buckets[i + 1] != null) {
                i++
                path.lineTo(x(i), y(s.buckets[i]!!))
            }
            val fill = Path(path)
            fill.lineTo(x(i), bottom)
            fill.lineTo(x(begin), bottom)
            fill.close()
            p.shader =
                LinearGradient(
                    0f,
                    top,
                    0f,
                    bottom,
                    Color.argb(54, Color.red(accent), Color.green(accent), Color.blue(accent)),
                    Color.TRANSPARENT,
                    Shader.TileMode.CLAMP,
                )
            p.style = Paint.Style.FILL
            c.drawPath(fill, p)
            p.shader = null
            p.color = accent
            p.style = Paint.Style.STROKE
            p.strokeWidth = 2.4f * d
            p.strokeJoin = Paint.Join.ROUND
            c.drawPath(path, p)
            p.style = Paint.Style.FILL
            c.drawCircle(x(i), y(s.buckets[i]!!), 2.8f * d, p)
            i++
        }
        for (j in 0..2) {
            p.textAlign = listOf(Paint.Align.LEFT, Paint.Align.CENTER, Paint.Align.RIGHT)[j]
            p.color = muted
            val time = s.start + (s.end - s.start) * j / 2
            c.drawText(
                dateText(time, if (period == Period.DAY_VIEW) "HH:mm" else "d MMM"),
                left + (right - left) * j / 2,
                bottom + 19 * d,
                p,
            )
        }
        cursor?.let { n ->
            s.buckets.getOrNull(n)?.let { v ->
                p.color = accent
                p.strokeWidth = d
                c.drawLine(x(n), top, x(n), bottom, p)
                c.drawCircle(x(n), y(v), 4.5f * d, p)
            }
        }
    }

    override fun performClick(): Boolean {
        super.performClick()
        return true
    }

    override fun onTouchEvent(e: MotionEvent): Boolean {
        val s = summary ?: return false
        when (e.actionMasked) {
            MotionEvent.ACTION_DOWN,
            MotionEvent.ACTION_MOVE -> {
                parent.requestDisallowInterceptTouchEvent(true)
                cursor =
                    (((e.x - 35 * d) / (width - 44 * d)) * s.buckets.size)
                        .toInt()
                        .coerceIn(s.buckets.indices)
                onSelect?.invoke(cursor)
                invalidate()
            }
            MotionEvent.ACTION_UP,
            MotionEvent.ACTION_CANCEL -> {
                parent.requestDisallowInterceptTouchEvent(false)
                if (e.actionMasked == MotionEvent.ACTION_UP) performClick()
                cursor = null
                onSelect?.invoke(null)
                invalidate()
            }
        }
        return true
    }
}
