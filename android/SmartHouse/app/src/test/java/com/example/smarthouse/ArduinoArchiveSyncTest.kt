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
            onEnd = {
                events += "end:$it"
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
    fun failedOrDamagedArchiveNeverStartsLiveStreaming() {
        for (wire in listOf(
            "SD ERROR\n$liveFrame\n",
            "SD BEGIN\nSD ERROR\n$liveFrame\n",
            "SD BEGIN\nDATA:broken\nSD END\n$liveFrame\n",
            "SD BEGIN\nDATA:truncatedSD END\n$liveFrame\n",
        )) {
            val archive = ArduinoArchiveSync({ 0L }, {}, { fail("Unexpected archive completion") })
            assertThrows(ArduinoArchiveException::class.java) {
                ArduinoProtocol.receive(
                    wire.byteInputStream(), ZoneOffset.UTC, { 0L },
                    save = { throw AssertionError("Unexpected saved frame") },
                    send = { fail("Unexpected ACK") },
                    onSaved = { fail("Unexpected live reading") },
                    archive = archive,
                )
            }
            assertFalse(archive.isLive)
        }
    }

    @Test
    fun waitsForBeginAndResetsArchiveWatchdogWithValidRecords() {
        var elapsed = 0L
        val archive = ArduinoArchiveSync({ elapsed }, {}, {})
        archive.signal("SD END")
        assertFalse(archive.isLive)
        elapsed = 14_999
        assertNull(archive.timeoutMessage())
        elapsed++
        assertNotNull(archive.timeoutMessage())
        archive.signal("SD BEGIN")
        elapsed += 59_999
        assertNull(archive.timeoutMessage())
        archive.stored(ArduinoSave.REPEAT)
        elapsed += 59_999
        assertNull(archive.timeoutMessage())
        elapsed++
        assertNotNull(archive.timeoutMessage())
    }

    @Test
    fun emptyArchiveStartsLiveWithZeroNewRecords() {
        val counts = mutableListOf<Int>()
        val archive = ArduinoArchiveSync({ 0L }, {}, counts::add)
        archive.signal("SD BEGIN")
        archive.signal("SD END")
        assertEquals(listOf(0), counts)
        assertTrue(archive.isLive)
        assertNull(archive.timeoutMessage())
    }
}
