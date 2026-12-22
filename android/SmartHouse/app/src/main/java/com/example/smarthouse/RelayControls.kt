package com.example.smarthouse

import android.app.Activity
import android.app.AlertDialog
import android.text.InputType
import android.widget.EditText

internal fun relayPin(channel: Int): String = if (channel == 1) "D6" else "D7"

internal fun RelayState.description(): String {
    val output = if (enabled) "выход включён" else "выход выключен"
    val modeLabel = when (mode) {
        "M" -> "Ручной таймер"
        "O" -> "Принудительно выключено"
        else -> "Автоматический режим"
    }
    val ruleLabel = when (rule.type) {
        RelayRuleType.NONE -> rule.type.label
        RelayRuleType.SCHEDULE -> "${clockTime(rule.on)}–${clockTime(rule.off)} по часам Arduino"
        RelayRuleType.HUMIDITY -> "${rule.type.label} · вкл. ${rule.on}%, выкл. ${rule.off}%"
        else -> "${rule.type.label} · вкл. ${rule.on}, выкл. ${rule.off} отсч. АЦП"
    }
    val status = when (activeLevel) {
        "0" -> "$modeLabel · $output\nАктивный уровень LOW"
        "1" -> "$modeLabel · $output\nАктивный уровень HIGH"
        else -> "Активный уровень не настроен"
    }
    return "$status\n$ruleLabel"
}

private fun clockTime(value: Int): String =
    (value / 100).toString().padStart(2, '0') + ":" + (value % 100).toString().padStart(2, '0')

internal fun showRelayControls(activity: Activity, ui: ScreenKit, state: RelayState, send: (String) -> Unit) {
    val pin = relayPin(state.channel)
    val needsLevel = state.activeLevel == "?"
    val firstAction = if (needsLevel) "Настроить активный уровень" else "Включить по таймеру"
    val actions = arrayOf(firstAction, "Выключить", "Включить автоматику", "Изменить правило")
    AlertDialog.Builder(activity)
        .setTitle("Реле ${state.channel} · $pin")
        .setItems(actions) { _, index ->
            when (index) {
                0 -> if (needsLevel) chooseActiveLevel(activity, pin, send) else manualDuration(activity, ui, send)
                1 -> send("O")
                2 -> send("A")
                3 -> chooseRule(activity, ui, state.rule, send)
            }
        }
        .setNegativeButton("Отмена", null)
        .show()
}

private fun chooseActiveLevel(activity: Activity, pin: String, send: (String) -> Unit) {
    val levels = listOf("0" to "LOW · включение низким уровнем", "1" to "HIGH · включение высоким уровнем")
    AlertDialog.Builder(activity)
        .setTitle("Активный уровень · $pin")
        .setItems(levels.map { it.second }.toTypedArray()) { _, index ->
            val (level, label) = levels[index]
            AlertDialog.Builder(activity)
                .setTitle(label)
                .setMessage(
                    "Сверь уровень с маркировкой модуля и отключи нагрузку. " +
                        "После сохранения Arduino может сразу применить сохранённое правило."
                )
                .setPositiveButton("Сохранить") { _, _ -> send("P:$level") }
                .setNegativeButton("Отмена", null)
                .show()
        }
        .setNegativeButton("Отмена", null)
        .show()
}

private fun manualDuration(activity: Activity, ui: ScreenKit, send: (String) -> Unit) =
    with(ui) {
        val content = col().apply { pad(22, 8) }
        val seconds = numericInput(activity, 30)
        content.put(label("Длительность, от 1 до 3600 секунд", 14f))
        content.put(seconds)
        val dialog = AlertDialog.Builder(activity)
            .setTitle("Включить реле")
            .setView(content)
            .setPositiveButton("Включить", null)
            .setNegativeButton("Отмена", null)
            .show()
        dialog.getButton(AlertDialog.BUTTON_POSITIVE).setOnClickListener {
            val duration = seconds.text.toString().toIntOrNull()
            if (duration == null || duration !in 1..3600) {
                seconds.error = "Введи число от 1 до 3600."
            } else {
                send("M:$duration")
                dialog.dismiss()
            }
        }
    }

private fun chooseRule(activity: Activity, ui: ScreenKit, current: RelayRule, send: (String) -> Unit) {
    val types = RelayRuleType.entries
    AlertDialog.Builder(activity)
        .setTitle("Правило реле")
        .setItems(types.map { it.label }.toTypedArray()) { _, i ->
            val type = types[i]
            if (type == RelayRuleType.NONE) {
                AlertDialog.Builder(activity)
                    .setTitle("Удалить правило?")
                    .setMessage("Arduino выключит этот канал.")
                    .setPositiveButton("Удалить") { _, _ -> send(RelayRule(type, 0, 0).command()) }
                    .setNegativeButton("Отмена", null)
                    .show()
            } else editRule(activity, ui, type, current, send)
        }
        .setNegativeButton("Отмена", null)
        .show()
}

private fun editRule(
    activity: Activity,
    ui: ScreenKit,
    type: RelayRuleType,
    current: RelayRule,
    send: (String) -> Unit,
) = with(ui) {
    val unit = when (type) {
        RelayRuleType.HUMIDITY -> "%"
        RelayRuleType.SCHEDULE -> "ЧЧММ"
        else -> "отсч. АЦП"
    }
    val content = col().apply { pad(22, 8) }
    val existing = current.takeIf { it.type == type }
    val on = numericInput(activity, existing?.on)
    val off = numericInput(activity, existing?.off)
    content.put(label("Включение · $unit", 14f))
    content.put(on)
    content.put(label("Выключение · $unit", 14f))
    content.put(off)
    val hint = when (type) {
        RelayRuleType.HUMIDITY -> "0–100%. Порог включения ≥ порога выключения."
        RelayRuleType.LIGHT_ABOVE -> "0–1023. Порог включения ≥ порога выключения."
        RelayRuleType.LIGHT_BELOW -> "0–1023. Порог включения < порога выключения."
        else -> "Укажи разное время включения и выключения, например 1900 и 2300."
    }
    content.put(label(hint, 13f, muted))
    val dialog = AlertDialog.Builder(activity)
        .setTitle(type.label)
        .setView(content)
        .setPositiveButton("Сохранить", null)
        .setNegativeButton("Отмена", null)
        .show()
    dialog.getButton(AlertDialog.BUTTON_POSITIVE).setOnClickListener {
        val start = on.text.toString().toIntOrNull()
        val stop = off.text.toString().toIntOrNull()
        val rule = if (start != null && stop != null) RelayRule(type, start, stop) else null
        if (rule == null || !rule.isValid()) {
            off.error = hint
        } else {
            send(rule.command())
            dialog.dismiss()
        }
    }
}

private fun numericInput(activity: Activity, value: Int?) =
    EditText(activity).apply {
        inputType = InputType.TYPE_CLASS_NUMBER
        setSingleLine()
        setText(value?.toString().orEmpty())
    }
