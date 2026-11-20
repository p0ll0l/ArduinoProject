package com.example.smarthouse

import android.os.Handler
import android.os.Looper
import java.time.Instant
import java.time.ZoneId
import kotlin.math.PI
import kotlin.math.cos
import kotlin.math.roundToInt
import kotlin.math.sin

const val HOUR = 3_600_000L
const val DAY = 24 * HOUR

enum class Period(val duration: Long, val bins: Int) {
    DAY_VIEW(DAY, 24),
    WEEK_VIEW(7 * DAY, 28),
}

enum class Metric(val column: String, val label: String, val unit: String) {
    TEMP("t", "Температура", "°C"),
    HUM("h", "Влажность", "%"),
}

data class Reading(
    val time: Long,
    val temperature: Double?,
    val humidity: Double?,
    val light: Int?,
    val coRaw: Int?,
    val relay: Boolean?,
    val battery: Boolean?,
)

data class Summary(
    val minimum: Double?,
    val average: Double?,
    val maximum: Double?,
    val count: Long,
    val start: Long,
    val end: Long,
    val buckets: List<Double?>,
)

/**
 * The future SPP adapter delivers complete samples and confirmed relay states through the same
 * callback.
 */
interface ClimateSource {
    val sourceId: String

    fun start(onReading: (Reading) -> Unit)

    fun stop()

    fun setRelay(enabled: Boolean)
}

class MockClimateSource(var battery: Boolean, private var relay: Boolean) : ClimateSource {
    override val sourceId = "demo.v1"
    private val handler = Handler(Looper.getMainLooper())
    private var sink: ((Reading) -> Unit)? = null
    private val tick =
        object : Runnable {
            override fun run() {
                val target = sink ?: return
                target(sampleAt(System.currentTimeMillis(), battery, relay))
                handler.postDelayed(this, if (battery) 60_000 else 2_000)
            }
        }

    override fun start(onReading: (Reading) -> Unit) {
        stop()
        sink = onReading
        tick.run()
    }

    override fun stop() {
        handler.removeCallbacks(tick)
        sink = null
    }

    fun refresh() {
        handler.removeCallbacks(tick)
        if (sink != null) tick.run()
    }

    override fun setRelay(enabled: Boolean) {
        relay = enabled
        refresh()
    }

    companion object {
        fun sampleAt(time: Long, battery: Boolean = false, relay: Boolean = false): Reading {
            val local = Instant.ofEpochMilli(time).atZone(ZoneId.systemDefault())
            val phase = local.toLocalTime().toSecondOfDay() * 2 * PI / 86400
            val days = time.toDouble() / DAY
            val detail = 0.38 * sin(phase * 3 + days) + 0.18 * cos(phase * 7)
            val temp = 22.8 - 1.75 * cos(phase - 0.8) + 0.65 * sin(days * 1.2) + detail
            val humidity = 47.5 + 5.0 * cos(phase - 0.5) + 2.6 * sin(days * 0.9) - detail * 2
            val light = (450 - 330 * cos(phase)).roundToInt()
            return Reading(
                time,
                (temp * 10).roundToInt() / 10.0,
                (humidity * 10).roundToInt() / 10.0,
                light,
                if (battery) null else (250 + 30 * sin(phase)).roundToInt(),
                relay,
                battery,
            )
        }
    }
}
