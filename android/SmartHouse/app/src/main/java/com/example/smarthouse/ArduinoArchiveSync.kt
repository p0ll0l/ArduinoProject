package com.example.smarthouse

/** Prefer the marked SD replay. Use READY/ACK when the module doesn't start or finish it. */
internal class ArduinoArchiveSync(
    private val now: () -> Long,
    private val onBegin: () -> Unit,
    private val onEnd: (newRecords: Int, fallbackReason: String?) -> Unit,
) {
    private enum class Phase { WAITING, IMPORTING, LIVE }

    private data class Progress(val phase: Phase, val lastActivity: Long)

    private var progress = Progress(Phase.WAITING, now())
    private var newRecords = 0

    @get:Synchronized val acceptsData get() = progress.phase != Phase.WAITING
    @get:Synchronized val isLive get() = progress.phase == Phase.LIVE

    @Synchronized fun signal(line: String) {
        if (isLive) return
        when (line) {
            "SD BEGIN" -> {
                if (progress.phase == Phase.WAITING) onBegin()
                progress = Progress(Phase.IMPORTING, now())
            }
            "SD END" -> {
                if (progress.phase != Phase.IMPORTING) return
                finish()
            }
            "SD ERROR" -> finish("Arduino сообщил об ошибке чтения microSD.")
        }
    }

    @Synchronized fun stored(result: ArduinoSave) {
        if (progress.phase != Phase.IMPORTING) return
        if (result is ArduinoSave.New) newRecords++
        progress = Progress(Phase.IMPORTING, now())
    }

    @Synchronized fun malformedData() {
        if (progress.phase == Phase.IMPORTING) {
            finish("Получен повреждённый пакет microSD.")
        }
    }

    @Synchronized fun checkTimeout(): Boolean {
        val state = progress
        val elapsed = now() - state.lastActivity
        val reason = when {
            state.phase == Phase.WAITING && elapsed >= 7_000 ->
                "Arduino не начал автоматическую выгрузку microSD."
            state.phase == Phase.IMPORTING && elapsed >= 15_000 ->
                "Автоматическая выгрузка microSD прервалась."
            else -> return false
        }
        finish(reason)
        return true
    }

    private fun finish(fallbackReason: String? = null) {
        onEnd(newRecords, fallbackReason)
        progress = Progress(Phase.LIVE, now())
    }
}
