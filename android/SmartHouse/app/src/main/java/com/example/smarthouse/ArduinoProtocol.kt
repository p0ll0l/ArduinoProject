package com.example.smarthouse

import java.io.IOException
import java.io.InputStream
import java.time.DateTimeException
import java.time.LocalDateTime
import java.time.ZoneId
import java.time.format.DateTimeFormatter
import java.time.format.ResolverStyle
import java.util.Locale

internal data class ArduinoPacket(
    val id: String,
    val payload: String,
    val reading: Reading,
) {
    val hasDeviceTime get() = reading.hasDeviceTime
}

internal sealed interface ArduinoSave {
    data class New(val roomId: Long) : ArduinoSave

    data object REPEAT : ArduinoSave

    data object CONFLICT : ArduinoSave
}

internal class ArduinoRecordConflict :
    IOException("Arduino returned a different payload for a saved record ID")

internal object ArduinoProtocol {
    const val READY = "READY\n"
    private const val MAX_LINE = 128
    private val headers = listOf("DATA:", "RELAY", "SD ").map { it.toByteArray(Charsets.US_ASCII) }
    private val frame =
        Regex(
            """DATA:([0-9]{1,10}-[0-9]{1,10}|legacy-[0-9]{1,10});(T:(-?[0-9]+\.[0-9]|NA);H:(-?[0-9]+\.[0-9]|NA);L:([0-9]{1,4});CO:([0-9]{1,4});DT:(NO_RTC|[0-9]{4}-[0-9]{2}-[0-9]{2} [0-9]{2}:[0-9]{2}:[0-9]{2}))"""
        )
    private val rtc =
        DateTimeFormatter.ofPattern("uuuu-MM-dd HH:mm:ss", Locale.ROOT)
            .withResolverStyle(ResolverStyle.STRICT)

    fun parse(line: String, receivedAt: Long, zone: ZoneId): ArduinoPacket? {
        if (line.length > MAX_LINE) return null
        val match = frame.matchEntire(line) ?: return null
        val (id, payload, temp, humidity, light, co, date) = match.destructured
        val lightValue = light.toInt()
        val coValue = co.toInt()
        if (lightValue > 1023 || coValue > 1023) return null
        val humidityValue = humidity.toDoubleOrNull()?.takeIf { it in 0.0..100.0 }
        val time =
            if (date == "NO_RTC") receivedAt
            else
                try {
                    LocalDateTime.parse(date, rtc).atZone(zone).toInstant().toEpochMilli()
                } catch (_: DateTimeException) {
                    return null
                }
        return ArduinoPacket(
            id,
            payload,
            Reading(
                time, temp.toDoubleOrNull(), humidityValue, lightValue, coValue,
                hasDeviceTime = date != "NO_RTC",
            ),
        )
    }

    /** Find the next DATA header after a truncated frame. Acknowledge only saved records. */
    fun receive(
        input: InputStream,
        zone: ZoneId,
        clock: () -> Long,
        save: (ArduinoPacket) -> ArduinoSave,
        send: (String) -> Unit,
        onSaved: (RoomReading) -> Unit,
        onRelay: (RelayReply) -> Unit = {},
        archive: ArduinoArchiveSync? = null,
    ) {
        val line = ByteArray(MAX_LINE)
        var size = 0
        var header: ByteArray? = null
        var headerBytes = 0
        val chunk = ByteArray(256)
        while (true) {
            val count = input.read(chunk)
            if (count < 0) return
            for (index in 0 until count) {
                val byte = chunk[index]
                val candidate = header
                if (candidate != null && byte == candidate[headerBytes]) {
                    if (++headerBytes == candidate.size) {
                        if (size > 0 && line[0] == 'D'.code.toByte()) {
                            archive?.malformedData()
                        }
                        // A frame prefix cannot appear in a valid payload.
                        candidate.copyInto(line)
                        size = candidate.size
                        header = null
                        continue
                    }
                } else {
                    header = headers.firstOrNull { byte == it[0] }
                    headerBytes = 1
                }
                if (size == 0) continue
                if (byte == 10.toByte()) {
                    val frame = String(line, 0, size, Charsets.US_ASCII).trimEnd('\r')
                    size = 0
                    if (frame.startsWith("RELAY")) {
                        RelayReply.parse(frame)?.let(onRelay)
                        continue
                    }
                    if (frame.startsWith("SD ")) {
                        archive?.signal(frame)
                        continue
                    }
                    if (archive?.acceptsData == false) continue
                    val replaying = archive?.isLive == false
                    val packet = parse(frame, clock(), zone)
                    if (packet == null) {
                        archive?.malformedData()
                        continue
                    }
                    val stored = save(packet)
                    if (stored == ArduinoSave.CONFLICT) throw ArduinoRecordConflict()
                    if (replaying) {
                        archive?.stored(stored)
                        continue
                    }
                    try {
                        send("ACK:" + packet.id + "\n")
                    } finally {
                        // The reading is already stored even if the connection drops during ACK.
                        if (stored is ArduinoSave.New)
                            onSaved(RoomReading(stored.roomId, packet.reading))
                    }
                } else if (size < line.size) {
                    line[size++] = byte
                } else {
                    if (line[0] == 'D'.code.toByte()) archive?.malformedData()
                    size = 0
                }
            }
        }
    }
}
