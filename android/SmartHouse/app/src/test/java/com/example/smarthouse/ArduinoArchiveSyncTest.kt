package com.example.smarthouse

import java.time.ZoneOffset
import org.junit.Assert.*
import org.junit.Test

class ArduinoArchiveSyncTest {
    private val savedFrame = "DATA:12-1;T:22.0;H:45.0;L:212;CO:317;DT:2026-12-11 20:00:00"
    private val liveFrame = "DATA:12-2;T:23.0;H:47.0;L:230;CO:332;DT:2026-12-11 20:00:10"

    @Test
    fun persistsArchiveBeforeReadyAndPublishesOnlyNewLiveFrames() {
        val events = mutableListOf<String>()
        val ids = mutableSetOf<String>()
        val archive = ArduinoArchiveSync(
            now = { 0L },
            onBegin = { events += "begin" },
            onEnd = { count, reason ->
                assertNull(reason)
                events += "end:$count"
                events += ArduinoProtocol.READY
            },
        )
        val input = listOf(
            savedFrame, "SD BEGIN", savedFrame, savedFrame, "SD END", savedFrame, liveFrame,
        ).joinToString("\r\n", postfix = "\r\n").byteInputStream()
        val chunks = object : java.io.FilterInputStream(input) {
            override fun read(b: ByteArray): Int = super.read(b, 0, 3)
        }

        ArduinoProtocol.receive(
            chunks, ZoneOffset.UTC, { 0L },
            save = {
                events += "save:${it.id}"
                if (ids.add(it.id)) ArduinoSave.New(DEFAULT_ROOM.id) else ArduinoSave.REPEAT
            },
            send = { events += it },
            onSaved = { events += "display:${it.reading.temperature}" },
            archive = archive,
        )

        assertTrue(archive.isLive)
        assertEquals(
            listOf(
                "begin", "save:12-1", "save:12-1", "end:1", "READY\n",
                "save:12-1", "ACK:12-1\n", "save:12-2", "ACK:12-2\n", "display:23.0",
            ),
            events,
        )
    }

    @Test
    fun failedOrDamagedArchiveSwitchesToAcknowledgedStreaming() {
        for (wire in listOf(
            "SD ERROR\n$liveFrame\n",
            "SD BEGIN\nSD ERROR\n$liveFrame\n",
            "SD BEGIN\nDATA:broken\nSD END\n$liveFrame\n",
            "SD BEGIN\nDATA:truncatedSD END\n$liveFrame\n",
        )) {
            val events = mutableListOf<String>()
            val archive = ArduinoArchiveSync({ 0L }, {}) { count, reason ->
                assertEquals(0, count)
                assertNotNull(reason)
                events += ArduinoProtocol.READY
            }
            ArduinoProtocol.receive(
                wire.byteInputStream(), ZoneOffset.UTC, { 0L },
                save = {
                    events += "save:${it.id}"
                    ArduinoSave.New(DEFAULT_ROOM.id)
                },
                send = events::add,
                onSaved = { events += "display:${it.reading.temperature}" },
                archive = archive,
            )
            assertTrue(archive.isLive)
            assertEquals(listOf("READY\n", "save:12-2", "ACK:12-2\n", "display:23.0"), events)
        }
    }

    @Test
    fun keepsAlreadySavedHistoryWhenAnSdErrorInterruptsReplay() {
        val events = mutableListOf<String>()
        val savedIds = mutableSetOf<String>()
        val archive = ArduinoArchiveSync(
            now = { 0L },
            onBegin = { events += "begin" },
            onEnd = { count, reason ->
                assertNotNull(reason)
                events += "end:$count"
                events += ArduinoProtocol.READY
            },
        )
        val wire = listOf(
            "SD BEGIN", savedFrame, "RELAYERR:17:LEVEL", "SD ERROR",
            savedFrame, "SD END", liveFrame,
        ).joinToString("\r\n", postfix = "\r\n")

        ArduinoProtocol.receive(
            wire.byteInputStream(), ZoneOffset.UTC, { 0L },
            save = { packet ->
                events += "save:${packet.id}"
                if (savedIds.add(packet.id)) ArduinoSave.New(DEFAULT_ROOM.id) else ArduinoSave.REPEAT
            },
            send = events::add,
            onSaved = { events += "display:${it.reading.temperature}" },
            onRelay = {
                assertEquals(RelayReply.Error(17, "LEVEL"), it)
                events += "relay error"
            },
            archive = archive,
        )

        assertTrue(archive.isLive)
        assertEquals(setOf("12-1", "12-2"), savedIds)
        assertEquals(
            listOf(
                "begin", "save:12-1", "relay error", "end:1", "READY\n",
                "save:12-1", "ACK:12-1\n", "save:12-2", "ACK:12-2\n", "display:23.0",
            ),
            events,
        )
    }

    @Test
    fun startsAcknowledgedStreamingWhenTheModuleDoesNotSendBegin() {
        var elapsed = 0L
        val reasons = mutableListOf<String?>()
        val archive = ArduinoArchiveSync({ elapsed }, {}) { _, reason -> reasons += reason }
        archive.signal("SD END")
        assertFalse(archive.isLive)
        elapsed = 6_999
        assertFalse(archive.checkTimeout())
        elapsed++
        assertTrue(archive.checkTimeout())
        assertTrue(archive.isLive)
        archive.signal("SD BEGIN")
        archive.signal("SD END")
        assertFalse(archive.checkTimeout())
        assertEquals(1, reasons.size)
        assertNotNull(reasons.single())
    }

    @Test
    fun resetsArchiveWatchdogWithValidRecordsAndPreservesSavedCountOnTimeout() {
        var elapsed = 0L
        val counts = mutableListOf<Int>()
        val archive = ArduinoArchiveSync({ elapsed }, {}) { count, reason ->
            assertNotNull(reason)
            counts += count
        }
        archive.signal("SD BEGIN")
        elapsed += 14_999
        assertFalse(archive.checkTimeout())
        archive.stored(ArduinoSave.New(DEFAULT_ROOM.id))
        elapsed += 14_999
        assertFalse(archive.checkTimeout())
        elapsed++
        assertTrue(archive.checkTimeout())
        assertEquals(listOf(1), counts)
    }

    @Test
    fun emptyArchiveStartsLiveWithZeroNewRecords() {
        val counts = mutableListOf<Int>()
        val archive = ArduinoArchiveSync({ 0L }, {}) { count, reason ->
            assertNull(reason)
            counts += count
        }
        archive.signal("SD BEGIN")
        archive.signal("SD END")
        assertEquals(listOf(0), counts)
        assertTrue(archive.isLive)
        assertFalse(archive.checkTimeout())
    }

    @Test
    fun deliversRelayRepliesBeforeAnyArchiveMarkers() {
        val replies = mutableListOf<RelayReply>()
        val archive = ArduinoArchiveSync({ 0L }, {}, { _, _ -> fail("Unexpected archive completion") })
        val wire = "$savedFrame\r\nRELAY:42:1:0:A:H:65:60:0\r\n"
        ArduinoProtocol.receive(
            wire.byteInputStream(), ZoneOffset.UTC, { 0L },
            save = { throw AssertionError("Unexpected telemetry before the archive") },
            send = { fail("Unexpected ACK") },
            onSaved = { fail("Unexpected live reading") },
            onRelay = replies::add,
            archive = archive,
        )
        val expected = RelayState(1, false, "A", RelayRule(RelayRuleType.HUMIDITY, 65, 60), "0")
        assertEquals(listOf(RelayReply.Status(42, expected)), replies)
    }
}
