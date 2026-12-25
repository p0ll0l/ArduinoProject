package com.example.smarthouse

const val HOUR = 3_600_000L
const val DAY = 24 * HOUR

enum class Period(val duration: Long, val bins: Int) {
    DAY_VIEW(DAY, 24),
    WEEK_VIEW(7 * DAY, 28),
}

enum class Metric(val column: String, val label: String, val unit: String, val shortLabel: String = label) {
    TEMP("t", "Температура", "°C"),
    HUM("h", "Влажность", "%"),
    LIGHT("light", "Освещённость", "отсч. АЦП", "Свет"),
    CO("co", "Угарный газ · MQ-7", "отсч. АЦП", "CO"),
}

internal data class Room(val id: Long, val name: String)

internal val DEFAULT_ROOM = Room(1, "Гостиная")
internal val UNASSIGNED_ROOM = Room(0, "Без комнаты")

data class Reading(
    val time: Long,
    val temperature: Double?,
    val humidity: Double?,
    val light: Int?,
    val coRaw: Int?,
    val hasDeviceTime: Boolean = true,
)

internal data class RoomReading(val roomId: Long, val reading: Reading)

data class Summary(
    val minimum: Double?,
    val average: Double?,
    val maximum: Double?,
    val count: Long,
    val start: Long,
    val end: Long,
    val buckets: List<Double?>,
)
