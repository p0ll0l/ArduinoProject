package com.example.smarthouse

import java.io.IOException
import java.time.Instant
import java.time.ZoneId
import org.junit.Assert.*
import org.junit.Test

class ArduinoProtocolTest {
    private val zone = ZoneId.of("Europe/Moscow")
    private val receivedAt = 1_800_000_000_000L
    private val live = "DATA:12-7;T:24.5;H:45.2;L:620;CO:310;DT:2026-11-17 20:30:05"
    private val legacy = "DATA:legacy-42;T:NA;H:NA;L:0;CO:1023;DT:NO_RTC"

    @Test
    fun parsesFirmwareDateAndAnalogReadings() {
        val packet = ArduinoProtocol.parse(live, receivedAt, zone)!!
        assertEquals("12-7", packet.id)
        assertEquals(Instant.parse("2026-11-17T17:30:05Z").toEpochMilli(), packet.reading.time)
        assertEquals(24.5, packet.reading.temperature)
        assertEquals(45.2, packet.reading.humidity)
        assertEquals(620, packet.reading.light)
        assertEquals(310, packet.reading.coRaw)
        assertTrue(packet.hasDeviceTime)
    }

    @Test
    fun acceptsLegacyRecordWithoutClockOrDhtReading() {
        val packet = ArduinoProtocol.parse(legacy, receivedAt, zone)!!
        assertEquals("legacy-42", packet.id)
        assertEquals(receivedAt, packet.reading.time)
        assertNull(packet.reading.temperature)
        assertNull(packet.reading.humidity)
        assertFalse(packet.hasDeviceTime)
        assertEquals(1023, packet.reading.coRaw)
    }

    @Test
    fun keepsOtherReadingsWhenHumidityIsOutsideTheSensorRange() {
        val humidityReadings = listOf("-0.1" to null, "100.1" to null, "0.0" to 0.0, "100.0" to 100.0)
        for ((reported, expected) in humidityReadings) {
            val line = live.replace("H:45.2", "H:$reported")
            val packet = checkNotNull(ArduinoProtocol.parse(line, receivedAt, zone))
            assertEquals("H:$reported", expected, packet.reading.humidity)
            assertEquals(24.5, packet.reading.temperature)
            assertEquals(line.substringAfter(';'), packet.payload)
        }
    }

    @Test
    fun rejectsInvalidDatesAnalogValuesAndTrailingFields() {
        val invalid =
            listOf(
                live.replace("2026-11-17", "2026-02-30"),
                live.replace("L:620", "L:1024"),
                live.replace("CO:310", "CO:1024"),
                live + ";R:1",
                live.substringBefore(";DT:"),
            )
        invalid.forEach { assertNull(it, ArduinoProtocol.parse(it, receivedAt, zone)) }
    }

    @Test
    fun skipsInvalidCompleteFrameAndKeepsReceiving() {
        val invalid = live.replace("12-7;", "12-8;").replace("L:620", "L:1024")
        val wire = listOf(live, invalid, legacy).joinToString("\r\n", postfix = "\r\n")
        val saved = mutableListOf<String>()
        val acknowledgements = mutableListOf<String>()
        val readings = mutableListOf<RoomReading>()

        ArduinoProtocol.receive(
            wire.byteInputStream(),
            zone,
            { receivedAt },
            save = { packet ->
                saved.add(packet.id)
                val room = if (packet.hasDeviceTime) DEFAULT_ROOM else UNASSIGNED_ROOM
                ArduinoSave.New(room.id)
            },
            send = acknowledgements::add,
            onSaved = readings::add,
        )

        assertEquals(listOf("12-7", "legacy-42"), saved)
        assertEquals(listOf("ACK:12-7\n", "ACK:legacy-42\n"), acknowledgements)
        assertEquals(listOf(DEFAULT_ROOM.id, UNASSIGNED_ROOM.id), readings.map { it.roomId })
    }

    @Test
    fun confirmsSavedAndRepeatedFramesAfterPersistenceAndSkipsIncompleteInput() {
        val calls = mutableListOf<String>()
        val wire = ("x".repeat(130) + "\n" + live + "\r\n" + live + "\n" + legacy).byteInputStream()
        val chunks =
            object : java.io.FilterInputStream(wire) {
                override fun read(b: ByteArray): Int = super.read(b, 0, 3)
            }
        var count = 0
        ArduinoProtocol.receive(
            chunks,
            zone,
            { receivedAt },
            save = {
                calls.add("save:${it.id}")
                if (count++ == 0) ArduinoSave.New(DEFAULT_ROOM.id) else ArduinoSave.REPEAT
            },
            send = { calls.add(it) },
            onSaved = { calls.add("publish") },
        )
        assertEquals(listOf("save:12-7", "ACK:12-7\n", "publish", "save:12-7", "ACK:12-7\n"), calls)
    }

    @Test
    fun resynchronizesAtDataHeaderAfterInterruptedOrOversizedFrame() {
        val interrupted = live.substringBefore(";H:")
        val wire =
            (interrupted + live + "\r\n" + interrupted + "x".repeat(130) + legacy + "\n")
                .byteInputStream()
        val chunks =
            object : java.io.FilterInputStream(wire) {
                override fun read(b: ByteArray): Int = super.read(b, 0, 3)
            }
        val saved = mutableListOf<String>()
        val acknowledgements = mutableListOf<String>()
        ArduinoProtocol.receive(
            chunks,
            zone,
            { receivedAt },
            save = {
                saved.add(it.id)
                ArduinoSave.New(DEFAULT_ROOM.id)
            },
            send = acknowledgements::add,
            onSaved = {},
        )
        assertEquals(listOf("12-7", "legacy-42"), saved)
        assertEquals(listOf("ACK:12-7\n", "ACK:legacy-42\n"), acknowledgements)
    }

    @Test
    fun receivesRelayRepliesBetweenDataFramesWithoutAcknowledgingThem() {
        val reply = "RELAY:42:1:0:A:H:50:50:0"
        val error = "RELAYERR:44:EEPROM"
        val incomplete = live.substringBefore(";H:")
        val wire = "$live\r\n$incomplete$reply\r\nRELAY:43:2:$legacy\n$error\r\n"
        val chunks =
            object : java.io.FilterInputStream(wire.byteInputStream()) {
                override fun read(b: ByteArray): Int = super.read(b, 0, 2)
            }
        val saved = mutableListOf<String>()
        val acknowledgements = mutableListOf<String>()
        val replies = mutableListOf<RelayReply>()

        ArduinoProtocol.receive(
            chunks,
            zone,
            { receivedAt },
            save = {
                saved.add(it.id)
                ArduinoSave.New(DEFAULT_ROOM.id)
            },
            send = acknowledgements::add,
            onSaved = {},
            onRelay = replies::add,
        )

        assertEquals(listOf("12-7", "legacy-42"), saved)
        assertEquals(listOf("ACK:12-7\n", "ACK:legacy-42\n"), acknowledgements)
        assertEquals(listOf(RelayReply.parse(reply), RelayReply.parse(error)), replies)
    }

    @Test
    fun publishesSavedReadingWhenAcknowledgementFailsAndSkipsTheRetry() {
        val roomId = 42L
        val readings = mutableListOf<RoomReading>()
        val disconnect = IOException("Bluetooth disconnected while sending ACK")
        val savedIds = mutableSetOf<String>()
        var ackAttempts = 0

        fun receiveFrame() {
            ArduinoProtocol.receive(
                (live + "\n").byteInputStream(),
                zone,
                { receivedAt },
                save = { packet ->
                    if (savedIds.add(packet.id)) ArduinoSave.New(roomId) else ArduinoSave.REPEAT
                },
                send = { ack ->
                    assertEquals("ACK:12-7\n", ack)
                    if (++ackAttempts == 1) throw disconnect
                },
                onSaved = readings::add,
            )
        }

        assertSame(disconnect, assertThrows(IOException::class.java, ::receiveFrame))
        val reading = checkNotNull(ArduinoProtocol.parse(live, receivedAt, zone)).reading
        assertEquals(listOf(RoomReading(roomId, reading)), readings)

        receiveFrame()
        assertEquals(2, ackAttempts)
        assertEquals(listOf(RoomReading(roomId, reading)), readings)
    }

    @Test
    fun leavesConflictingOrUnsavedRecordUnacknowledged() {
        val outgoing = mutableListOf<String>()
        for (save in
            listOf<(ArduinoPacket) -> ArduinoSave>(
                { ArduinoSave.CONFLICT },
                { throw IOException("Storage unavailable") },
            )) {
            assertThrows(IOException::class.java) {
                ArduinoProtocol.receive(
                    (live + "\n").byteInputStream(),
                    zone,
                    { receivedAt },
                    save = save,
                    send = outgoing::add,
                    onSaved = { fail("Published unsaved frame") },
                )
            }
        }
        assertTrue(outgoing.isEmpty())
    }
}
