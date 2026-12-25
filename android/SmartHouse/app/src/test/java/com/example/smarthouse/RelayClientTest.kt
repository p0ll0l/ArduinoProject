package com.example.smarthouse

import org.junit.Assert.*
import org.junit.Test

class RelayClientTest {
    @Test
    fun acceptsOnlyThePendingRequestAndChannel() {
        lateinit var client: RelayClient
        client = RelayClient({ command ->
            val (_, id, channel, action) = command.trim().split(':')
            assertEquals("2", channel)
            assertEquals("G", action)
            client.accept(checkNotNull(RelayReply.parse("RELAYERR:65535:ARG")))
            client.accept(checkNotNull(RelayReply.parse("RELAY:$id:1:0:O:X:0:0:1")))
            client.accept(checkNotNull(RelayReply.parse("RELAY:$id:2:1:A:B:100:100:0")))
        })

        assertEquals(
            RelayState(2, true, "A", RelayRule(RelayRuleType.LIGHT_ABOVE, 100, 100), "0"),
            client.read(2),
        )
    }

    @Test
    fun confirmsSavedRuleViaReadbackWithoutRepeatingTheWrite() {
        val commands = mutableListOf<String>()
        lateinit var client: RelayClient
        client = RelayClient({ command ->
            commands.add(command)
            val id = command.split(':')[1]
            if (command.endsWith(":G\n")) {
                val staleId = commands.first().split(':')[1]
                client.accept(checkNotNull(RelayReply.parse("RELAY:$staleId:1:0:A:H:55:50:0")))
                client.accept(checkNotNull(RelayReply.parse("RELAY:$id:1:1:A:H:60:50:0")))
            }
        }, timeoutMs = 30)

        val result = client.change(1, RelayRule(RelayRuleType.HUMIDITY, 60, 50).command())
        assertEquals(
            RelayChange.Confirmed(RelayState(1, true, "A", RelayRule(RelayRuleType.HUMIDITY, 60, 50), "0")),
            result,
        )
        assertEquals(listOf("1:S:H:60:50\n", "1:G\n"), commands.map { it.split(':', limit = 3)[2] })
    }

    @Test
    fun doesNotConfirmADifferentRuleEvenWhenRequestIdMatches() {
        lateinit var client: RelayClient
        client = RelayClient({ command ->
            val id = command.split(':')[1]
            assertTrue(command.endsWith(":2:S:S:2300:630\n"))
            client.accept(checkNotNull(RelayReply.parse("RELAY:$id:2:0:A:X:0:0:0")))
        })

        assertEquals(
            RelayChange.Uncertain(RelayState(2, false, "A", RelayRule(RelayRuleType.NONE, 0, 0), "0")),
            client.change(2, RelayRule(RelayRuleType.SCHEDULE, 2300, 630).command()),
        )
    }

    @Test
    fun confirmsActiveLevelAfterReadingItBackWithoutRepeatingTheWrite() {
        val commands = mutableListOf<String>()
        lateinit var client: RelayClient
        client = RelayClient({ command ->
            commands.add(command)
            if (command.endsWith(":2:G\n")) {
                val id = command.split(':')[1]
                client.accept(checkNotNull(RelayReply.parse("RELAY:$id:2:0:O:X:0:0:1")))
            }
        }, timeoutMs = 30)

        assertEquals(
            RelayChange.Confirmed(RelayState(2, false, "O", RelayRule(RelayRuleType.NONE, 0, 0), "1")),
            client.change(2, "P:1"),
        )
        assertEquals(listOf("2:P:1\n", "2:G\n"), commands.map { it.split(':', limit = 3)[2] })
    }

    @Test
    fun doesNotConfirmAnActiveLevelThatDiffersFromTheRequest() {
        lateinit var client: RelayClient
        client = RelayClient({ command ->
            val id = command.split(':')[1]
            assertTrue(command.endsWith(":1:P:0\n"))
            client.accept(checkNotNull(RelayReply.parse("RELAY:$id:1:0:A:X:0:0:?")))
        })

        assertEquals(
            RelayChange.Uncertain(RelayState(1, false, "A", RelayRule(RelayRuleType.NONE, 0, 0), "?")),
            client.change(1, "P:0"),
        )
    }

    @Test
    fun reportsFirmwareRejectionAndAllowsAnotherCommand() {
        lateinit var client: RelayClient
        client = RelayClient({ command ->
            val id = command.split(':')[1]
            val reply = if (command.endsWith(":O\n")) "RELAY:$id:2:0:O:X:0:0:?"
            else "RELAYERR:$id:LEVEL"
            client.accept(checkNotNull(RelayReply.parse(reply)))
        })

        assertEquals(RelayChange.Rejected("LEVEL"), client.change(2, "M:30"))
        assertEquals(
            RelayChange.Confirmed(RelayState(2, false, "O", RelayRule(RelayRuleType.NONE, 0, 0), "?")),
            client.change(2, "O"),
        )
    }

    @Test
    fun validatesRulesUsingFirmwareLimits() {
        assertTrue(RelayRule(RelayRuleType.HUMIDITY, 50, 50).isValid())
        assertTrue(RelayRule(RelayRuleType.SCHEDULE, 2300, 630).isValid())
        assertFalse(RelayRule(RelayRuleType.HUMIDITY, 101, 50).isValid())
        assertFalse(RelayRule(RelayRuleType.LIGHT_BELOW, 250, 250).isValid())
        assertFalse(RelayRule(RelayRuleType.SCHEDULE, 1260, 2300).isValid())
        assertNull(RelayReply.parse("RELAY:0:1:1:A:H:60:50:0"))
        assertNull(RelayReply.parse("RELAY:5:3:1:A:H:60:50:0"))
        assertNull(RelayReply.parse("RELAY:5:1:1:A:B:1024:100:0"))
    }
}
