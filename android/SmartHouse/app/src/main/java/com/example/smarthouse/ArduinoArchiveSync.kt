package com.example.smarthouse

import java.io.IOException

internal class ArduinoArchiveException(message: String) : IOException(message)

/** The Nano starts its read-only microSD replay before the client sends READY. */
internal class ArduinoArchiveSync(
    private val now: () -> Long,
    private val onBegin: () -> Unit,
    private val onEnd: (newRecords: Int) -> Unit,
) {
    private enum class Phase { WAITING, IMPORTING, LIVE }

    private data class Progress(val phase: Phase, val lastActivity: Long)

    @Volatile private var progress = Progress(Phase.WAITING, now())
    private var newRecords = 0

    val acceptsData get() = progress.phase != Phase.WAITING
    val isLive get() = progress.phase == Phase.LIVE

    fun signal(line: String) {
        if (isLive) return
        when (line) {
            "SD BEGIN" -> {
                if (progress.phase == Phase.WAITING) onBegin()
                progress = Progress(Phase.IMPORTING, now())
            }
            "SD END" -> {
                if (progress.phase != Phase.IMPORTING) return
                onEnd(newRecords)
                progress = Progress(Phase.LIVE, now())
            }
            "SD ERROR" -> throw ArduinoArchiveException("Arduino не смог прочитать microSD.")
        }
    }

    fun stored(result: ArduinoSave) {
        if (progress.phase != Phase.IMPORTING) return
        if (result is ArduinoSave.New) newRecords++
        progress = Progress(Phase.IMPORTING, now())
    }

    fun malformedData() {
        if (progress.phase == Phase.IMPORTING) {
            throw ArduinoArchiveException("Повреждён пакет при загрузке истории с microSD.")
        }
    }

    fun timeoutMessage(): String? {
        val state = progress
        val elapsed = now() - state.lastActivity
        return when {
            state.phase == Phase.WAITING && elapsed >= 15_000 ->
                "Arduino не начал выгрузку microSD. Проверь карту и уведомления JDY-31."
            state.phase == Phase.IMPORTING && elapsed >= 60_000 ->
                "Выгрузка microSD прервалась. Переподключись к Arduino."
            else -> null
        }
    }
}
