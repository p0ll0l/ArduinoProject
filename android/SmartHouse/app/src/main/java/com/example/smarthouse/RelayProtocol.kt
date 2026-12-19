package com.example.smarthouse

import java.util.concurrent.CompletableFuture
import java.util.concurrent.TimeUnit
import java.util.concurrent.TimeoutException
import java.util.concurrent.atomic.AtomicInteger
import java.util.concurrent.atomic.AtomicReference

internal enum class RelayRuleType(val code: String, val label: String) {
    NONE("X", "Без правила"),
    HUMIDITY("H", "Влажность"),
    LIGHT_BELOW("L", "Свет ниже порога"),
    LIGHT_ABOVE("B", "Свет выше порога"),
    SCHEDULE("S", "Расписание"),
}

internal data class RelayRule(val type: RelayRuleType, val on: Int, val off: Int) {
    fun isValid(): Boolean =
        when (type) {
            RelayRuleType.NONE -> on == 0 && off == 0
            RelayRuleType.HUMIDITY -> on in 0..100 && off in 0..on
            RelayRuleType.LIGHT_ABOVE -> on in 0..1023 && off in 0..on
            RelayRuleType.LIGHT_BELOW -> off in 1..1023 && on in 0 until off
            RelayRuleType.SCHEDULE -> validTime(on) && validTime(off) && on != off
        }

    fun command(): String {
        require(isValid())
        return "S:${type.code}:$on:$off"
    }

    private fun validTime(value: Int) = value in 0..2359 && value % 100 < 60
}

internal data class RelayState(
    val channel: Int,
    val enabled: Boolean,
    val mode: String,
    val rule: RelayRule,
    val activeLevel: String,
)

internal sealed interface RelayReply {
    val id: Int

    data class Status(override val id: Int, val state: RelayState) : RelayReply
    data class Error(override val id: Int, val code: String) : RelayReply

    companion object {
        fun parse(line: String): RelayReply? {
            val fields = line.split(':')
            val id = fields.getOrNull(1)?.toIntOrNull()?.takeIf { it in 1..65535 } ?: return null
            if (fields[0] == "RELAYERR" && fields.size == 3 && fields[2] in setOf("ARG", "LEVEL", "EEPROM"))
                return Error(id, fields[2])
            if (fields[0] != "RELAY" || fields.size != 9) return null
            val channel = fields[2].toIntOrNull()?.takeIf { it in 1..2 } ?: return null
            val output = fields[3]
            val mode = fields[4]
            val level = fields[8]
            if (output !in setOf("0", "1") || mode !in setOf("A", "M", "O") || level !in setOf("0", "1", "?"))
                return null
            val type = RelayRuleType.entries.firstOrNull { it.code == fields[5] } ?: return null
            val on = fields[6].toIntOrNull() ?: return null
            val off = fields[7].toIntOrNull() ?: return null
            val rule = RelayRule(type, on, off).takeIf { it.isValid() } ?: return null
            return Status(id, RelayState(channel, output == "1", mode, rule, level))
        }
    }
}

internal sealed interface RelayChange {
    data class Confirmed(val state: RelayState) : RelayChange
    data class Rejected(val code: String) : RelayChange
    data class Uncertain(val current: RelayState?) : RelayChange
}

/** Call from the relay worker. Incoming replies arrive on the Bluetooth reader. */
internal class RelayClient(
    private val send: (String) -> Unit,
    private val timeoutMs: Long = 3_000,
) {
    private data class Pending(
        val id: Int,
        val channel: Int,
        val reply: CompletableFuture<RelayReply> = CompletableFuture(),
    )

    private val pending = AtomicReference<Pending?>()

    fun accept(reply: RelayReply) {
        val request = pending.get() ?: return
        if (reply.id != request.id) return
        if (reply is RelayReply.Status && reply.state.channel != request.channel) return
        request.reply.complete(reply)
    }

    fun read(channel: Int): RelayState? = (exchange(channel, "G") as? RelayReply.Status)?.state

    fun change(channel: Int, command: String): RelayChange {
        val settingMatches: ((RelayState) -> Boolean)? = when (command.substringBefore(':')) {
            "S" -> { state -> state.mode == "A" && state.rule.command() == command }
            "P" -> { state -> state.activeLevel == command.substringAfter(':') }
            else -> null
        }
        return when (val reply = exchange(channel, command)) {
            is RelayReply.Status ->
                if (settingMatches == null || settingMatches(reply.state)) RelayChange.Confirmed(reply.state)
                else RelayChange.Uncertain(reply.state)
            is RelayReply.Error -> RelayChange.Rejected(reply.code)
            null -> {
                // Re-read the board without sending a second write (which could restart a timer).
                val current = read(channel)
                if (current != null && settingMatches?.invoke(current) == true) RelayChange.Confirmed(current)
                else RelayChange.Uncertain(current)
            }
        }
    }

    private fun exchange(channel: Int, command: String): RelayReply? {
        val request = Pending(nextId.updateAndGet { if (it == 65535) 1 else it + 1 }, channel)
        check(pending.compareAndSet(null, request))
        try {
            send("RC:${request.id}:$channel:$command\n")
            return request.reply.get(timeoutMs, TimeUnit.MILLISECONDS)
        } catch (_: TimeoutException) {
            return null
        } finally {
            pending.compareAndSet(request, null)
        }
    }

    private companion object {
        val nextId = AtomicInteger()
    }
}
