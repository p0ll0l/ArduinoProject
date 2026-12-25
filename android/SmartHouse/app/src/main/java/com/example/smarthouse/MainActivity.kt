package com.example.smarthouse

import android.Manifest
import android.annotation.SuppressLint
import android.app.*
import android.bluetooth.BluetoothAdapter
import android.bluetooth.BluetoothManager
import android.content.Context
import android.content.Intent
import android.content.pm.PackageManager
import android.graphics.Color
import android.os.*
import android.provider.Settings
import android.text.InputType
import android.text.method.PasswordTransformationMethod
import android.view.*
import android.view.inputmethod.InputMethodManager
import android.widget.*
import java.util.concurrent.Executors

class MainActivity : Activity() {
    private enum class TelemetryStage { CACHED, IMPORTING, WAITING_FOR_SAMPLE, LIVE }

    private lateinit var ui: ScreenKit
    private lateinit var account: Session
    private var profile: LocalProfile? = null
    private var history: History? = null
    private val db: History
        get() = checkNotNull(history)

    private var arduinoLink: ArduinoLink? = null
    private var arduinoAddress: String? = null
    private var arduinoName = "Arduino"
    private var roomList = listOf(DEFAULT_ROOM, UNASSIGNED_ROOM)
    private var selectedRoom = DEFAULT_ROOM
    private var assignedRoomId: Long? = null
    private var roomsLoaded = false
    private var roomChangePending = false

    private val bluetooth: BluetoothAdapter?
        get() = getSystemService(BluetoothManager::class.java)?.adapter

    private val mainHandler = Handler(Looper.getMainLooper())
    private var connectionStatus = "Arduino не подключён"
    private var telemetryStage = TelemetryStage.CACHED
    private var updateConnection: ((String) -> Unit)? = null
    private val relayStates = mutableMapOf<Int, RelayState>()
    private var relayBusy = false
    private var relayFeedback = ""
    private var updateRelays: (() -> Unit)? = null
    private val worker = Executors.newSingleThreadExecutor()
    private val prefs
        get() = getSharedPreferences(checkNotNull(profile).preferencesName, MODE_PRIVATE)

    private var foreground = false
    private var signedIn = false
    private var generation = 0
    private var tab = 0
    private var period = Period.DAY_VIEW
    private var metric = Metric.TEMP
    private var last: Reading? = null
    private var stats: Summary? = null
    private var historyRefreshPending = false
    private var request = 0
    private var updateLive: ((Reading) -> Unit)? = null
    private var updatePlot: ((Summary) -> Unit)? = null
    private lateinit var root: LinearLayout
    private lateinit var body: LinearLayout
    private var alarm = false
    private var formBusy = false
    private var registrationRequested = false
    private var systemBack: android.window.OnBackInvokedCallback? = null

    private fun syncBackNavigation() {
        if (Build.VERSION.SDK_INT < 33) return
        systemBack?.let { onBackInvokedDispatcher.unregisterOnBackInvokedCallback(it) }
        systemBack = null
        if (signedIn && roomsLoaded && tab != 0) {
            val callback =
                android.window.OnBackInvokedCallback {
                    tab = 0
                    drawStation()
                }
            onBackInvokedDispatcher.registerOnBackInvokedCallback(
                android.window.OnBackInvokedDispatcher.PRIORITY_DEFAULT,
                callback,
            )
            systemBack = callback
        }
    }

    override fun onCreate(saved: Bundle?) {
        super.onCreate(saved)
        ui = ScreenKit(this)
        account = Session(this)
        registrationRequested = saved?.getBoolean("registrationRequested") ?: false
        tab = saved?.getInt("tab", 0) ?: 0
        metric = Metric.entries.getOrElse(saved?.getInt("metric") ?: 0) { Metric.TEMP }
        period = Period.entries.getOrElse(saved?.getInt("period") ?: 0) { Period.DAY_VIEW }
        window.decorView.systemUiVisibility =
            View.SYSTEM_UI_FLAG_LIGHT_STATUS_BAR or
                View.SYSTEM_UI_FLAG_LIGHT_NAVIGATION_BAR or
                View.SYSTEM_UI_FLAG_LAYOUT_STABLE or
                View.SYSTEM_UI_FLAG_LAYOUT_FULLSCREEN or
                View.SYSTEM_UI_FLAG_LAYOUT_HIDE_NAVIGATION
        if (Build.VERSION.SDK_INT >= 29) {
            window.isNavigationBarContrastEnforced = false
            window.isStatusBarContrastEnforced = false
        }
        root =
            ui.col().apply {
                setBackgroundColor(paper)
                isFocusableInTouchMode = true
            }
        root.setOnApplyWindowInsetsListener { v, i ->
            if (Build.VERSION.SDK_INT >= 30) {
                val inset =
                    i.getInsets(
                        WindowInsets.Type.systemBars() or
                            WindowInsets.Type.displayCutout() or
                            WindowInsets.Type.ime()
                    )
                v.setPadding(inset.left, inset.top, inset.right, inset.bottom)
            } else
                v.setPadding(
                    i.systemWindowInsetLeft,
                    i.systemWindowInsetTop,
                    i.systemWindowInsetRight,
                    i.systemWindowInsetBottom,
                )
            i
        }
        setContentView(root)
        getSystemService(NotificationManager::class.java)
            .createNotificationChannel(
                NotificationChannel(
                    "climate",
                    "Пороги микроклимата",
                    NotificationManager.IMPORTANCE_DEFAULT,
                )
            )
    }

    override fun onStart() {
        super.onStart()
        foreground = true
        val active = account.activeProfile()
        if (active != null) openStation(active)
        else {
            closeProfile()
            showForm()
        }
    }

    override fun onStop() {
        foreground = false
        stopSource()
        super.onStop()
    }

    override fun onDestroy() {
        closeProfile()
        worker.shutdown()
        super.onDestroy()
    }

    override fun onSaveInstanceState(out: Bundle) {
        out.putInt("tab", tab)
        out.putInt("metric", metric.ordinal)
        out.putInt("period", period.ordinal)
        out.putBoolean("registrationRequested", registrationRequested)
        super.onSaveInstanceState(out)
    }

    private fun openStation(active: LocalProfile) {
        if (profile != active) {
            closeProfile()
            profile = active
            history = History(this, active.databaseName)
            arduinoAddress = prefs.getString("arduinoAddress", null)
            arduinoName = prefs.getString("arduinoName", null) ?: "Arduino"
        }
        registrationRequested = false
        signedIn = true
        startSource()
    }

    private fun closeProfile() {
        stopSource()
        val previous = history
        history = null
        profile = null
        signedIn = false
        request++
        last = null
        stats = null
        alarm = false
        roomsLoaded = false
        roomChangePending = false
        roomList = listOf(DEFAULT_ROOM, UNASSIGNED_ROOM)
        selectedRoom = DEFAULT_ROOM
        assignedRoomId = null
        if (previous != null) {
            worker.execute { previous.close() }
            getSystemService(NotificationManager::class.java).cancel(11)
        }
    }

    private fun stopSource() {
        generation++
        mainHandler.removeCallbacksAndMessages(null)
        historyRefreshPending = false
        arduinoLink?.stop()
        arduinoLink = null
        resetRelays()
    }

    private fun resetRelays() {
        relayStates.clear()
        relayFeedback = if (relayBusy) "Связь прервана. Исход команды неизвестен." else ""
        relayBusy = false
        updateRelays?.invoke()
    }

    private fun startSource() {
        stopSource()
        val turn = generation
        val address = arduinoAddress
        telemetryStage = if (address == null) TelemetryStage.CACHED else TelemetryStage.IMPORTING
        if (address != null) last = null
        val activeHistory = db
        val roomId = prefs.getLong("selectedRoom", DEFAULT_ROOM.id)
        val activeSource = address?.let { "arduino:$it" }
        roomsLoaded = false
        roomChangePending = false
        connectionStatus =
            if (address == null) "Arduino не подключён" else "Подключаемся к Arduino…"
        root.removeAllViews()
        syncBackNavigation()
        updateLive = null
        updatePlot = null
        updateConnection = null
        with(ui) { root.put(label("Загружаем комнаты…", 16f, muted).apply { pad(20, 28) }) }
        worker.execute {
            val prepared = runCatching {
                val rooms = activeHistory.rooms() + UNASSIGNED_ROOM
                val selected = rooms.firstOrNull { it.id == roomId } ?: DEFAULT_ROOM
                val assigned =
                    activeSource?.let {
                        val target =
                            if (selected.id == UNASSIGNED_ROOM.id) DEFAULT_ROOM else selected
                        activeHistory.assignRoom(
                            it,
                            target.id,
                            System.currentTimeMillis(),
                            onlyIfNew = true,
                        )
                    }
                Triple(rooms, selected, assigned)
            }
            runOnUiThread {
                if (!isCurrent(turn)) return@runOnUiThread
                val state = prepared.getOrNull()
                if (state == null) {
                    setConnectionMessage("Не удалось открыть историю датчиков.")
                    drawStation()
                    return@runOnUiThread
                }
                val (rooms, selected, assigned) = state
                if (selectedRoom != selected) {
                    last = null
                    stats = null
                }
                roomList = rooms
                selectedRoom = selected
                assignedRoomId = assigned
                roomsLoaded = true
                drawStation()
                loadLatest()
                if (address != null && activeSource != null)
                    connectArduino(turn, address, activeSource)
            }
        }
    }

    private fun loadLatest() {
        if (!canShowSavedReading()) return
        val turn = generation
        val room = selectedRoom
        val activeHistory = db
        worker.execute {
            val latest = runCatching { activeHistory.latest(room.id) }.getOrNull()
            runOnUiThread {
                if (
                    latest != null &&
                        isCurrent(turn) &&
                        canShowSavedReading() &&
                        selectedRoom == room &&
                        latest.time >= (last?.time ?: Long.MIN_VALUE)
                ) {
                    last = latest
                    updateLive?.invoke(latest)
                }
            }
        }
    }

    private fun canShowSavedReading() =
        telemetryStage == TelemetryStage.CACHED || telemetryStage == TelemetryStage.LIVE

    private fun selectRoom(room: Room) {
        selectedRoom = room
        prefs.edit().putLong("selectedRoom", room.id).apply()
        last = null
        stats = null
        request++
        drawStation()
        loadLatest()
    }

    private fun chooseRoom() {
        if (!roomsLoaded || roomChangePending) return
        val rooms = roomList
        AlertDialog.Builder(this)
            .setTitle("Комнаты")
            .setSingleChoiceItems(
                rooms.map(Room::name).toTypedArray(),
                rooms.indexOf(selectedRoom),
            ) { dialog, index ->
                dialog.dismiss()
                authorized { selectRoom(rooms[index]) }
            }
            .setPositiveButton("Добавить комнату") { _, _ -> authorized { addRoom() } }
            .setNegativeButton("Закрыть", null)
            .show()
    }

    private fun addRoom() {
        val name =
            EditText(this).apply {
                hint = "Например, спальня или зал"
                setSingleLine()
                filters = arrayOf(android.text.InputFilter.LengthFilter(40))
            }
        val dialog =
            AlertDialog.Builder(this)
                .setTitle("Новая комната")
                .setView(name)
                .setPositiveButton("Добавить", null)
                .setNegativeButton("Отмена", null)
                .create()
        dialog.setOnShowListener {
            val submit = dialog.getButton(AlertDialog.BUTTON_POSITIVE)
            submit.setOnClickListener {
                authorized {
                    val roomName = name.text.toString()
                    val activeHistory = db
                    val activeProfile = profile
                    submit.isEnabled = false
                    worker.execute {
                        val result = runCatching { activeHistory.addRoom(roomName) }
                        runOnUiThread {
                            if (!foreground || !signedIn || profile != activeProfile)
                                return@runOnUiThread
                            val room = result.getOrNull()
                            if (room == null) {
                                name.error =
                                    (result.exceptionOrNull() as? IllegalArgumentException)?.message
                                        ?: "Не удалось добавить комнату."
                                submit.isEnabled = true
                            } else {
                                roomList =
                                    (roomList.filter { it.id != UNASSIGNED_ROOM.id } +
                                            room +
                                            UNASSIGNED_ROOM)
                                        .distinctBy(Room::id)
                                dialog.dismiss()
                                selectRoom(room)
                            }
                        }
                    }
                }
            }
        }
        dialog.show()
    }

    private fun confirmRoomMove() {
        val address = arduinoAddress ?: return
        val target = selectedRoom
        if (target.id == UNASSIGNED_ROOM.id || target.id == assignedRoomId || roomChangePending)
            return
        AlertDialog.Builder(this)
            .setTitle("Перенести Arduino в «${target.name}»?")
            .setMessage(
                "Подтверди после физического переноса. Показания со временем до переноса останутся в прежней комнате."
            )
            .setPositiveButton("Перенести") { _, _ ->
                authorized {
                    val activeHistory = db
                    val turn = generation
                    val movedAt = System.currentTimeMillis()
                    roomChangePending = true
                    drawStation()
                    worker.execute {
                        val result = runCatching {
                            activeHistory.assignRoom("arduino:$address", target.id, movedAt)
                        }
                        runOnUiThread {
                            if (!isCurrent(turn)) return@runOnUiThread
                            roomChangePending = false
                            val assigned = result.getOrNull()
                            if (assigned != null) {
                                assignedRoomId = assigned
                                alarm = false
                            } else {
                                Toast.makeText(
                                        this,
                                        "Не удалось изменить комнату Arduino.",
                                        Toast.LENGTH_LONG,
                                    )
                                    .show()
                            }
                            drawStation()
                            loadLatest()
                        }
                    }
                }
            }
            .setNegativeButton("Отмена", null)
            .show()
    }

    private fun isCurrent(turn: Int): Boolean = foreground && signedIn && generation == turn

    private fun setConnectionMessage(message: String) {
        if (connectionStatus == message) return
        connectionStatus = message
        updateConnection?.invoke(message)
    }

    private fun hasBluetoothPermission(): Boolean =
        Build.VERSION.SDK_INT < 31 ||
            checkSelfPermission(Manifest.permission.BLUETOOTH_CONNECT) ==
                PackageManager.PERMISSION_GRANTED

    @SuppressLint("MissingPermission")
    private fun connectArduino(turn: Int, address: String, activeSource: String) {
        val adapter = bluetooth
        if (adapter == null) {
            setConnectionMessage("На этом устройстве недоступен Bluetooth Classic.")
            return
        }
        if (!hasBluetoothPermission()) {
            setConnectionMessage("Разреши доступ к устройствам поблизости.")
            return
        }
        if (!adapter.isEnabled) {
            setConnectionMessage("Включи Bluetooth и вернись в приложение.")
            return
        }
        val device = adapter.bondedDevices.firstOrNull { it.address == address }
        if (device == null) {
            setConnectionMessage("Сопряги модуль Arduino в настройках Bluetooth.")
            return
        }
        if (telemetryStage != TelemetryStage.IMPORTING) {
            telemetryStage = TelemetryStage.IMPORTING
            last = null
            drawStation()
        }
        setConnectionMessage("Подключаемся к Arduino…")
        var archiveWarning: String? = null
        arduinoLink =
            ArduinoLink(
                    applicationContext,
                    device,
                    activeSource,
                    checkNotNull(profile).databaseName,
                    onConnected = {
                        if (isCurrent(turn))
                            setConnectionMessage("Bluetooth подключён. Ждём историю с microSD…")
                    },
                    onArchiveStarted = {
                        if (isCurrent(turn)) setConnectionMessage("Загружаем историю с microSD…")
                    },
                    onArchiveFinished = { newRecords, fallbackReason ->
                        if (isCurrent(turn)) {
                            telemetryStage = TelemetryStage.WAITING_FOR_SAMPLE
                            archiveWarning = fallbackReason
                            setConnectionMessage(
                                if (fallbackReason == null)
                                    "История microSD загружена. Новых записей: $newRecords. Ждём текущий замер…"
                                else "$fallbackReason Запросили очередь по Bluetooth."
                            )
                            if (tab == 1) fetch()
                        }
                    },
                    onReading = { reading ->
                        if (isCurrent(turn)) {
                            telemetryStage = TelemetryStage.LIVE
                            val status =
                                if (reading.roomId == UNASSIGNED_ROOM.id)
                                    "Принимаем данные Arduino. Пакет в разделе «Без комнаты»."
                                else "Принимаем данные Arduino"
                            setConnectionMessage(archiveWarning?.let { "$status. $it" } ?: status)
                            receive(reading)
                        }
                    },
                    onRelayState = { channel, state ->
                        if (isCurrent(turn)) {
                            if (state == null) relayStates.remove(channel)
                            else relayStates[channel] = state
                            updateRelays?.invoke()
                        }
                    },
                    onRelayChange = { result ->
                        if (isCurrent(turn)) {
                            relayBusy = false
                            relayFeedback = when (result) {
                                is RelayChange.Confirmed ->
                                    if (result.state.activeLevel == "?")
                                        "Arduino подтвердил команду. Уровень срабатывания этого реле не настроен."
                                    else "Arduino подтвердил команду."
                                is RelayChange.Uncertain ->
                                    if (result.current != null) "Состояние перечитано. Проверь, применилось ли изменение."
                                    else "Исход команды неизвестен. Ждём обновления от Arduino."
                                is RelayChange.Rejected -> when (result.code) {
                                    "LEVEL" -> "На Arduino не настроен активный уровень реле."
                                    "EEPROM" -> "Arduino не удалось сохранить правило."
                                    else -> "Arduino отклонил параметры команды."
                                }
                            }
                            updateRelays?.invoke()
                        }
                    },
                    onDisconnected = { message, retry ->
                        if (isCurrent(turn)) {
                            resetRelays()
                            setConnectionMessage(message)
                            if (retry)
                                mainHandler.postDelayed(
                                    {
                                        if (isCurrent(turn))
                                            authorized {
                                                connectArduino(turn, address, activeSource)
                                            }
                                    },
                                    3000,
                                )
                        }
                    },
                )
                .also { it.start() }
    }

    private fun bluetoothSettings() {
        val intent = Intent(Settings.ACTION_BLUETOOTH_SETTINGS)
        if (intent.resolveActivity(packageManager) != null) startActivity(intent)
        else Toast.makeText(this, "Открой Bluetooth в настройках Android", Toast.LENGTH_LONG).show()
    }

    @SuppressLint("MissingPermission")
    private fun chooseArduino() {
        val adapter = bluetooth
        if (adapter == null) {
            AlertDialog.Builder(this)
                .setTitle("Bluetooth недоступен")
                .setMessage("Для связи с Arduino нужен телефон с Bluetooth Classic.")
                .setPositiveButton("Закрыть", null)
                .show()
            return
        }
        if (!hasBluetoothPermission()) {
            requestPermissions(arrayOf(Manifest.permission.BLUETOOTH_CONNECT), 13)
            return
        }
        val peers =
            if (adapter.isEnabled) adapter.bondedDevices.sortedBy { it.name ?: it.address }
            else emptyList()
        if (peers.isEmpty()) {
            AlertDialog.Builder(this)
                .setTitle("Сопряжение Arduino")
                .setMessage(
                    "Включи Bluetooth и сопряги SPP-модуль в настройках Android. Затем вернись и выбери его."
                )
                .setPositiveButton("Открыть настройки") { _, _ -> bluetoothSettings() }
                .setNegativeButton("Отмена", null)
                .show()
            return
        }
        val names = peers.map { "${it.name ?: "Устройство"}  ·  ${it.address}" }.toTypedArray()
        AlertDialog.Builder(this)
            .setTitle("Модуль Arduino")
            .setItems(names) { _, index ->
                val peer = peers[index]
                val name = peer.name ?: "Arduino"
                AlertDialog.Builder(this)
                    .setTitle("Принимать показания на телефон?")
                    .setMessage(
                        "Телефон сохраняет пакеты в локальной истории. Arduino считает подтверждённые записи доставленными и может удалить их с SD-карты. Если нужно отправить очередь в PostgreSQL, сначала прими её на ПК."
                    )
                    .setPositiveButton("Подключить") { _, _ ->
                        authorized { changeStation(peer.address, name) }
                    }
                    .setNegativeButton("Отмена", null)
                    .show()
            }
            .setNeutralButton("Настройки Bluetooth") { _, _ -> bluetoothSettings() }
            .setNegativeButton("Отмена", null)
            .show()
    }

    private fun changeStation(address: String?, name: String = "Arduino") {
        arduinoAddress = address
        arduinoName = name
        prefs.edit().putString("arduinoAddress", address).putString("arduinoName", name).apply()
        last = null
        stats = null
        alarm = false
        request++
        startSource()
    }

    private fun receive(sample: RoomReading) {
        if (!signedIn || !foreground) return
        if (account.activeProfile() != profile) {
            signOut()
            return
        }
        val r = sample.reading
        if (sample.roomId == assignedRoomId && System.currentTimeMillis() - r.time in 0..10_000) {
            checkThreshold(r)
        }
        if (sample.roomId != selectedRoom.id) return
        if (r.time >= (last?.time ?: Long.MIN_VALUE)) {
            last = r
            updateLive?.invoke(r)
        }
        if (tab == 1 && !historyRefreshPending) {
            historyRefreshPending = true
            // Catch up in batches when the Nano delivers its microSD queue.
            mainHandler.postDelayed({
                historyRefreshPending = false
                if (signedIn && foreground && tab == 1) fetch()
            }, 250)
        }
    }

    private fun checkThreshold(r: Reading) {
        val crossed =
            r.temperature?.let { it > prefs.getFloat("tempLimit", 26f) } == true ||
                r.humidity?.let { it > prefs.getFloat("humLimit", 60f) } == true
        if (
            crossed &&
                !alarm &&
                prefs.getBoolean("alerts", false) &&
                (Build.VERSION.SDK_INT < 33 ||
                    checkSelfPermission(Manifest.permission.POST_NOTIFICATIONS) ==
                        PackageManager.PERMISSION_GRANTED)
        ) {
            val open =
                PendingIntent.getActivity(
                    this,
                    0,
                    android.content.Intent(this, MainActivity::class.java),
                    PendingIntent.FLAG_IMMUTABLE or PendingIntent.FLAG_UPDATE_CURRENT,
                )
            val n =
                Notification.Builder(this, "climate")
                    .setSmallIcon(R.drawable.brand_icon)
                    .setContentTitle("$arduinoName • превышен порог")
                    .setContentText(
                        listOfNotNull(
                            r.temperature?.let { readingValue(it, Metric.TEMP.unit) },
                            r.humidity?.let { readingValue(it, Metric.HUM.unit) },
                        ).joinToString(" / ")
                    )
                    .setContentIntent(open)
                    .setAutoCancel(true)
                    .build()
            getSystemService(NotificationManager::class.java).notify(11, n)
        }
        alarm = crossed
    }

    private fun fetch() {
        val number = ++request
        val currentMetric = metric
        val currentPeriod = period
        val roomId = selectedRoom.id
        val activeHistory = db
        worker.execute {
            val result =
                activeHistory.summary(
                    roomId,
                    currentMetric,
                    currentPeriod,
                    System.currentTimeMillis(),
                )
            runOnUiThread {
                if (signedIn && foreground && tab == 1 && request == number) {
                    stats = result
                    updatePlot?.invoke(result)
                }
            }
        }
    }

    private fun authorized(f: () -> Unit) {
        if (signedIn && account.activeProfile() == profile) f() else signOut()
    }

    private fun signOut(register: Boolean = false) {
        account.logout()
        closeProfile()
        tab = 0
        registrationRequested = register
        showForm()
    }

    private fun showForm() {
        signedIn = false
        syncBackNavigation()
        updateLive = null
        updatePlot = null
        updateConnection = null
        updateRelays = null
        root.removeAllViews()
        val previous = account.owner
        val register = registrationRequested || previous == null
        with(ui) {
            val scroll =
                ScrollView(this@MainActivity).apply {
                    isFillViewport = true
                    isVerticalScrollBarEnabled = false
                }
            root.put(scroll, -1, -1)
            val wrap =
                col().apply {
                    pad(22, 18)
                    isFocusableInTouchMode = true
                }
            scroll.addView(wrap)
            wrap.put(brand())
            wrap.gap(20)
            wrap.put(hero("Мой дом", "ДОМАШНЯЯ СТАНЦИЯ", "Локальный доступ"), -1, 133)
            wrap.gap(25)
            wrap.put(serif(if (register) "Создать профиль" else "С возвращением", 30f))
            wrap.gap(7)
            wrap.put(
                label(
                    if (register) "Профиль и история хранятся на этом телефоне."
                    else "Введите пароль для доступа к станции.",
                    14f,
                    muted,
                )
            )
            fun field(hintText: String, password: Boolean): EditText =
                EditText(this@MainActivity).apply {
                    isSingleLine = true
                    setTextColor(ink)
                    setHintTextColor(muted)
                    textSize = 16f
                    hint = hintText
                    inputType =
                        if (password)
                            InputType.TYPE_CLASS_TEXT or InputType.TYPE_TEXT_VARIATION_PASSWORD
                        else InputType.TYPE_CLASS_TEXT or InputType.TYPE_TEXT_FLAG_NO_SUGGESTIONS
                    if (password) transformationMethod = PasswordTransformationMethod.getInstance()
                    background = box(this@MainActivity, Color.WHITE, 13, line)
                    pad(14, 6)
                    importantForAutofill = View.IMPORTANT_FOR_AUTOFILL_NO
                }
            wrap.gap(20)
            wrap.put(label("Имя профиля", 14f, ink, true))
            wrap.gap(7)
            val name = field("Ваше имя", false).apply { if (!register) setText(previous.orEmpty()) }
            wrap.put(name, -1, 50)
            wrap.gap(14)
            wrap.put(label("Пароль", 14f, ink, true))
            wrap.gap(7)
            val pass =
                field(if (register) "От 8 символов" else "Пароль профиля", true).apply {
                    setPadding(dp(14), 0, dp(54), 0)
                }
            val passBox = FrameLayout(this@MainActivity)
            passBox.addView(pass, FrameLayout.LayoutParams(-1, -1))
            val eye =
                icon("eye", muted, Color.TRANSPARENT, 21).apply {
                    contentDescription = "Показать пароль"
                    setOnClickListener {
                        val hidden = pass.transformationMethod != null
                        pass.transformationMethod =
                            if (hidden) null else PasswordTransformationMethod.getInstance()
                        pass.setSelection(pass.text.length)
                        contentDescription = if (hidden) "Скрыть пароль" else "Показать пароль"
                    }
                }
            passBox.addView(eye, FrameLayout.LayoutParams(dp(50), -1, Gravity.END))
            wrap.put(passBox, -1, 50)
            val error =
                label("", 13f, terra).apply {
                    visibility = View.GONE
                    accessibilityLiveRegion = View.ACCESSIBILITY_LIVE_REGION_POLITE
                }
            wrap.gap(9)
            wrap.put(error)
            wrap.gap(6)
            lateinit var submit: Button
            submit =
                action(if (register) "Создать профиль" else "Войти") {
                    if (!formBusy) {
                        val username = name.text.toString().trim()
                        val password = pass.text.toString()
                        error.visibility = View.GONE
                        formBusy = true
                        submit.isEnabled = false
                        submit.text = if (register) "Создаём профиль…" else "Входим…"
                        (getSystemService(Context.INPUT_METHOD_SERVICE) as InputMethodManager)
                            .hideSoftInputFromWindow(pass.windowToken, 0)
                        worker.execute {
                            val result = runCatching { account.enter(username, password, register) }
                            runOnUiThread {
                                formBusy = false
                                if (!isDestroyed && foreground) {
                                    val active = result.getOrNull()
                                    if (active != null) {
                                        root.requestFocus()
                                        if (!signedIn || profile != active) openStation(active)
                                    } else {
                                        submit.isEnabled = true
                                        submit.text = if (register) "Создать профиль" else "Войти"
                                        error.text =
                                            (result.exceptionOrNull() as? IllegalArgumentException)
                                                ?.message
                                                ?: "Не удалось открыть профиль. Попробуйте ещё раз."
                                        error.visibility = View.VISIBLE
                                    }
                                }
                            }
                        }
                    }
                }
            wrap.put(submit, -1, 52)
            pass.setOnEditorActionListener { _, id, _ ->
                if (id == android.view.inputmethod.EditorInfo.IME_ACTION_DONE) {
                    submit.performClick()
                    true
                } else false
            }
            wrap.gap(16)
            if (previous != null) {
                wrap.put(
                    action(
                        if (register) "Вернуться ко входу" else "Создать новый профиль",
                        sage,
                        pine,
                    ) {
                        if (!formBusy) {
                            registrationRequested = !register
                            showForm()
                        }
                    },
                    -1,
                    48,
                )
                wrap.gap(12)
            }
            wrap.put(
                label("Локальный вход   ·   Сессия на 24 часа", 12f, muted).apply {
                    gravity = Gravity.CENTER
                }
            )
        }
    }

    private fun drawStation() {
        syncBackNavigation()
        updateLive = null
        updatePlot = null
        updateConnection = null
        updateRelays = null
        root.removeAllViews()
        with(ui) {
            val header =
                row().apply {
                    pad(20, 5)
                    put(brand(), 0, -2, 1f)
                }
            val profile =
                icon("user", pine, sage, 21, 24).apply {
                    contentDescription = "Профиль"
                    setOnClickListener { authorized { profileDialog() } }
                }
            header.put(profile, 46, 46)
            root.put(header)
            root.rule()
            val scroll =
                ScrollView(this@MainActivity).apply {
                    isVerticalScrollBarEnabled = false
                    isFillViewport = false
                }
            root.put(scroll, -1, 0, 1f)
            body = col().apply { pad(18, 18) }
            scroll.addView(body)
            val roomBar = row()
            roomBar.put(label("Комната: ${selectedRoom.name}", 14f, pine, true), 0, -2, 1f)
            roomBar.gap(10)
            roomBar.put(
                action("Комнаты", sage, pine) { authorized { chooseRoom() } }
                    .apply { isEnabled = roomsLoaded && !roomChangePending },
                -2,
                48,
            )
            body.put(roomBar)
            body.gap(12)
            when (tab) {
                0 -> home()
                1 -> analytics()
                else -> device()
            }
            root.rule()
            val bottom =
                row().apply {
                    setBackgroundColor(paper)
                    pad(8, 4)
                }
            listOf("Обзор" to "home", "История" to "chart", "Устройство" to "chip")
                .forEachIndexed { i, (name, glyph) ->
                    val item =
                        col().apply {
                            gravity = Gravity.CENTER
                            isSelected = i == tab
                            contentDescription = name
                            if (i == tab) background = box(this@MainActivity, sage, 14)
                            put(
                                Glyph(this@MainActivity, glyph, if (i == tab) pine else muted),
                                21,
                                21,
                            )
                            gap(3)
                            put(label(name, 11.5f, if (i == tab) pine else muted, i == tab), -2)
                            setOnClickListener {
                                authorized {
                                    if (tab != i) {
                                        tab = i
                                        drawStation()
                                    }
                                }
                            }
                        }
                    bottom.put(item, 0, 51, 1f)
                    if (i != 2) bottom.gap(6)
                }
            root.put(bottom)
        }
        last?.let { updateLive?.invoke(it) }
    }

    private fun profileDialog() {
        AlertDialog.Builder(this)
            .setTitle(profile?.name)
            .setMessage("Локальный профиль. При выходе история измерений сохранится на телефоне.")
            .setNegativeButton("Закрыть", null)
            .setNeutralButton("Новый профиль") { _, _ -> signOut(register = true) }
            .setPositiveButton("Выйти") { _, _ -> signOut() }
            .show()
    }

    private fun home() =
        with(ui) {
            val date =
                dateText(System.currentTimeMillis(), "EEEE, d MMMM").replaceFirstChar {
                    it.titlecase(RU)
                }
            body.put(small(date.uppercase(RU)))
            body.gap(4)
            body.put(serif("Обзор", 32f))
            body.gap(14)
            body.put(hero(selectedRoom.name, "МОЙ ДОМ", "Arduino"), -1, 126)
            body.gap(18)
            body.put(label("Последний замер", 20f, ink, true))
            val time = label("—", 12f, muted)
            body.put(time)
            body.gap(9)
            val metrics = row()
            fun metricCard(m: Metric): Pair<LinearLayout, TextView> {
                val warm = m == Metric.TEMP || m == Metric.LIGHT
                val accent = if (warm) terra else lake
                val tile =
                    panel(if (warm) color("#F8EBDD") else color("#E4EFF0"), 17, null).apply {
                        pad(13)
                    }
                tile.put(
                    icon(
                        when (m) {
                            Metric.TEMP -> "temp"
                            Metric.HUM -> "drop"
                            Metric.LIGHT -> "bolt"
                            Metric.CO -> "wave"
                        },
                        accent,
                        if (warm) color("#F0D9C4") else color("#CFE3E5"),
                        18,
                    ),
                    31,
                    31,
                )
                tile.gap(10)
                tile.put(label(m.label, 13f, accent, true))
                tile.gap(5)
                val value = label("—", if (m == Metric.LIGHT || m == Metric.CO) 19f else 29f, ink, true)
                tile.put(value)
                tile.contentDescription = m.label + ", открыть историю"
                tile.setOnClickListener {
                    authorized {
                        metric = m
                        tab = 1
                        stats = null
                        drawStation()
                    }
                }
                return tile to value
            }
            val (tTile, t) = metricCard(Metric.TEMP)
            val (hTile, h) = metricCard(Metric.HUM)
            metrics.put(tTile, 0, -2, 1f)
            metrics.gap(10)
            metrics.put(hTile, 0, -2, 1f)
            body.put(metrics)
            body.gap(10)
            val sensors = row()
            val (lightTile, lightValue) = metricCard(Metric.LIGHT)
            val (coTile, coValue) = metricCard(Metric.CO)
            sensors.put(lightTile, 0, -2, 1f)
            sensors.gap(10)
            sensors.put(coTile, 0, -2, 1f)
            body.put(sensors)
            fun emptyReadingText(): String =
                when (telemetryStage) {
                    TelemetryStage.IMPORTING -> "Текущие показания появятся после загрузки истории с microSD."
                    TelemetryStage.WAITING_FOR_SAMPLE -> "Ждём следующий замер Arduino."
                    else ->
                        if (selectedRoom.id == UNASSIGNED_ROOM.id)
                            "Здесь появятся пакеты без точного времени или назначения."
                        else "В этой комнате пока нет показаний."
                }
            val emptyReadings = label(emptyReadingText(), 13f, muted)
            body.gap(8)
            body.put(emptyReadings)
            body.gap(18)
            val head = row()
            head.put(label("Оборудование", 20f, ink, true), 0, -2, 1f)
            body.put(head)
            body.gap(9)
            val tile = panel().apply { pad(14) }
            tile.put(equipmentRow("chip", arduinoName, "Bluetooth Classic"))
            tile.gap(8)
            val status = label(connectionStatus, 13f, muted)
            tile.put(status)
            updateConnection = {
                status.text = it
                emptyReadings.text = emptyReadingText()
            }
            tile.setOnClickListener {
                authorized {
                    tab = 2
                    drawStation()
                }
            }
            body.put(tile)
            updateLive = { r ->
                val timestamp = dateText(r.time, "d MMM, HH:mm:ss")
                time.text =
                    if (r.hasDeviceTime) timestamp
                    else "Время замера неизвестно. Принято $timestamp"
                t.text = readingValue(r.temperature, Metric.TEMP.unit)
                h.text = readingValue(r.humidity, Metric.HUM.unit)
                lightValue.text = analogValue(r.light)
                coValue.text = analogValue(r.coRaw)
                tTile.contentDescription =
                    "Температура ${r.temperature?.let { t.text } ?: "недоступна"}. Открыть историю"
                hTile.contentDescription =
                    "Влажность ${r.humidity?.let { h.text } ?: "недоступна"}. Открыть историю"
                lightTile.contentDescription = "Освещённость: ${lightValue.text}. Открыть историю"
                coTile.contentDescription = "Угарный газ MQ-7: ${coValue.text}. Открыть историю"
                emptyReadings.visibility = View.GONE
            }
        }

    private fun analytics() =
        with(ui) {
            body.put(small("ARDUINO"))
            body.gap(4)
            body.put(serif("История", 32f))
            body.gap(14)
            body.put(
                tabs(listOf("День", "Неделя"), period.ordinal) { i ->
                    authorized {
                        period = Period.entries[i]
                        stats = null
                        drawStation()
                    }
                }
            )
            body.gap(12)
            val graph = panel()
            body.put(graph)
            val head = row()
            head.put(label(metric.label, 20f, ink, true), 0, -2, 1f)
            head.put(
                pill(
                    metric.unit,
                    if (metric == Metric.TEMP) color("#F8EBDD") else color("#DEECEC"),
                    if (metric == Metric.TEMP) terra else lake,
                ),
                -2,
            )
            graph.put(head)
            graph.gap(5)
            val range = label("Загрузка измерений…", 12.5f, muted)
            graph.put(range)
            graph.gap(12)
            val plot =
                Plot(this@MainActivity).apply {
                    metric = this@MainActivity.metric
                    period = this@MainActivity.period
                }
            graph.put(plot, -1, 160)
            graph.gap(5)
            val hint = label("", 12f, muted)
            graph.put(hint)
            body.gap(10)
            Metric.entries.chunked(2).forEach { metrics ->
                body.put(
                    tabs(metrics.map { it.shortLabel }, metrics.indexOf(metric)) { i ->
                        authorized {
                            metric = metrics[i]
                            stats = null
                            drawStation()
                        }
                    }
                )
                body.gap(4)
            }
            body.gap(18)
            body.put(label("Сводка за период", 19f, ink, true))
            body.gap(9)
            val summaryBox = panel().apply { pad(13) }
            val values = row()
            val outputs =
                listOf("Минимум", "Среднее", "Максимум").mapIndexed { index, title ->
                    val cell = col()
                    val v = label("—", 20f, ink, true)
                    cell.put(label(title, 11.5f, muted))
                    cell.gap(7)
                    cell.put(v)
                    values.put(cell, 0, -2, 1f)
                    if (index != 2) values.gap(5)
                    v
                }
            summaryBox.put(values)
            summaryBox.gap(12)
            summaryBox.rule()
            summaryBox.gap(10)
            val count = label("Измерений за период: —", 12.5f, muted)
            summaryBox.put(count)
            body.put(summaryBox)
            val caption =
                if (period == Period.DAY_VIEW) "Среднее за каждый час"
                else "Среднее за каждые 6 часов"
            updatePlot = { s ->
                range.text =
                    dateText(s.start, "d MMM, HH:mm") + " — " + dateText(s.end, "d MMM, HH:mm")
                hint.text = if (s.count > 0) caption else "За этот период ещё нет показаний"
                listOf(s.minimum, s.average, s.maximum).forEachIndexed { i, v ->
                    outputs[i].text = readingValue(v, metric.unit)
                }
                count.text = "Измерений за период: " + s.count
                plot.summary = s
                plot.contentDescription = metric.label + ", " + caption
                plot.invalidate()
                plot.onSelect = { index ->
                    hint.text =
                        if (index == null) {
                            if (s.count > 0) caption else "За этот период ещё нет показаний"
                        } else
                            dateText(
                                s.start + index * (s.end - s.start) / s.buckets.size,
                                "d MMM, HH:mm",
                            ) + "   ·   " + readingValue(s.buckets[index], metric.unit)
                }
            }
            stats?.let { updatePlot?.invoke(it) }
            fetch()
        }

    private fun device() =
        with(ui) {
            body.put(small("МОЙ ДОМ"))
            body.gap(4)
            body.put(serif("Устройство", 32f))
            body.gap(14)
            val info = panel(sage, 19, null)
            val assignedRoom = roomList.firstOrNull { it.id == assignedRoomId }
            info.put(equipmentRow("chip", arduinoName, "Bluetooth Classic  ·  SPP"))
            info.gap(12)
            val status = label(connectionStatus, 14f, muted)
            info.put(status)
            updateConnection = { status.text = it }
            if (assignedRoom != null) {
                info.gap(8)
                info.put(label("Arduino находится в комнате «${assignedRoom.name}»", 14f, pine))
            }
            info.gap(12)
            info.put(
                action(if (arduinoAddress == null) "Подключить Arduino" else "Выбрать Arduino") {
                        authorized { chooseArduino() }
                    }
                    .apply { isEnabled = roomsLoaded && !roomChangePending }
            )
            if (arduinoAddress != null) {
                if (
                    assignedRoom != null &&
                        selectedRoom != UNASSIGNED_ROOM &&
                        selectedRoom != assignedRoom
                ) {
                    info.gap(8)
                    info.put(
                        action("Перенести Arduino в эту комнату", Color.WHITE, pine) {
                                authorized { confirmRoomMove() }
                            }
                            .apply { isEnabled = roomsLoaded && !roomChangePending }
                    )
                }
                info.gap(8)
                info.put(
                    action("Переподключиться", Color.WHITE, pine) { authorized { startSource() } }
                        .apply { isEnabled = !roomChangePending }
                )
                info.gap(8)
                info.put(
                    action("Отключить Arduino", Color.WHITE, pine) {
                            authorized { changeStation(null) }
                        }
                        .apply { isEnabled = !roomChangePending }
                )
            }
            body.put(info)
            body.gap(18)
            val extra = panel()
            extra.put(label("Датчики выбранной комнаты", 16f, ink, true))
            extra.gap(10)
            val extraValue = label("—", 13f, muted)
            extra.put(extraValue)
            body.put(extra)
            body.gap(12)
            relayPanel()
            body.gap(12)
            val notify = panel()
            val enabled = prefs.getBoolean("alerts", false)
            val alerts =
                Switch(this@MainActivity).apply {
                    contentDescription = "Уведомления о порогах"
                    isChecked = enabled
                }
            notify.put(equipmentRow("temp", "Уведомления", "При превышении порога", alerts))
            notify.gap(10)
            notify.put(action("Настроить пороги", sage, pine) { authorized { editLimits() } })
            alerts.setOnCheckedChangeListener { _, on ->
                authorized {
                    if (
                        on &&
                            Build.VERSION.SDK_INT >= 33 &&
                            checkSelfPermission(Manifest.permission.POST_NOTIFICATIONS) !=
                                PackageManager.PERMISSION_GRANTED
                    )
                        requestPermissions(arrayOf(Manifest.permission.POST_NOTIFICATIONS), 12)
                    else {
                        prefs.edit().putBoolean("alerts", on).apply()
                        alarm = false
                    }
                }
            }
            body.put(notify)
            updateLive = { r ->
                extraValue.text =
                    "Свет: ${analogValue(r.light)}\nMQ-7: ${analogValue(r.coRaw)}"
            }
        }

    private fun relayPanel() =
        with(ui) {
            val panel = panel()
            panel.put(label("Реле Arduino", 16f, ink, true))
            val channels = (1..2).map { channel ->
                panel.gap(10)
                val status = label("Ожидаем состояние от Arduino", 13f, muted)
                panel.put(label("Реле $channel · ${relayPin(channel)}", 14f, ink, true))
                panel.put(status)
                panel.gap(5)
                val control = action("Управлять реле $channel", sage, pine) {
                    authorized {
                        val link = arduinoLink
                        val state = relayStates[channel]
                        if (link != null && state != null && !relayBusy) {
                            showRelayControls(this@MainActivity, ui, state) { command ->
                                authorized {
                                    if (arduinoLink === link && !relayBusy) {
                                        relayBusy = link.changeRelay(channel, command)
                                        relayFeedback = if (relayBusy) "Ждём ответ Arduino…"
                                        else "Bluetooth-соединение недоступно."
                                        updateRelays?.invoke()
                                    }
                                }
                            }
                        }
                    }
                }
                panel.put(control)
                status to control
            }
            val feedback = label("", 13f, muted)
            panel.gap(8)
            panel.put(feedback)
            updateRelays = {
                channels.forEachIndexed { index, (status, control) ->
                    val state = relayStates[index + 1]
                    status.text = state?.description() ?: "Ожидаем состояние от Arduino"
                    control.isEnabled = state != null && !relayBusy
                }
                feedback.text = relayFeedback
                feedback.visibility = if (relayFeedback.isEmpty()) View.GONE else View.VISIBLE
            }
            updateRelays?.invoke()
            body.put(panel)
        }

    private fun readingValue(value: Double?, unit: String): String =
        value?.let { "${number(it)} $unit" } ?: "—"

    private fun analogValue(value: Int?): String =
        value?.let { "$it отсч. АЦП" } ?: "нет данных"

    private fun editLimits() =
        with(ui) {
            val content = col().apply { pad(22, 12) }
            fun input(title: String, key: String, initial: Float): EditText {
                content.put(label(title, 14f))
                val e = EditText(this@MainActivity)
                e.inputType =
                    InputType.TYPE_CLASS_NUMBER or
                        InputType.TYPE_NUMBER_FLAG_DECIMAL or
                        InputType.TYPE_NUMBER_FLAG_SIGNED
                e.setSingleLine(true)
                e.setText(prefs.getFloat(key, initial).toString())
                content.put(e)
                return e
            }
            val t = input("Температура, °C", "tempLimit", 26f)
            val h = input("Влажность, %", "humLimit", 60f)
            val dlg =
                AlertDialog.Builder(this@MainActivity)
                    .setTitle("Верхние пороги")
                    .setView(content)
                    .setPositiveButton("Сохранить", null)
                    .setNegativeButton("Отмена", null)
                    .create()
            dlg.setOnShowListener {
                dlg.getButton(AlertDialog.BUTTON_POSITIVE).setOnClickListener {
                    val tv = t.text.toString().replace(',', '.').toFloatOrNull()
                    val hv = h.text.toString().replace(',', '.').toFloatOrNull()
                    when {
                        tv == null || tv !in -40f..80f -> t.error = "От −40 до 80 °C"
                        hv == null || hv !in 0f..100f -> h.error = "От 0 до 100 %"
                        else ->
                            authorized {
                                prefs
                                    .edit()
                                    .putFloat("tempLimit", tv)
                                    .putFloat("humLimit", hv)
                                    .apply()
                                alarm = false
                                dlg.dismiss()
                            }
                    }
                }
            }
            dlg.show()
        }

    override fun onRequestPermissionsResult(
        code: Int,
        permissions: Array<out String>,
        results: IntArray,
    ) {
        super.onRequestPermissionsResult(code, permissions, results)
        if (code == 13) {
            if (results.firstOrNull() == PackageManager.PERMISSION_GRANTED) {
                if (signedIn) authorized { chooseArduino() }
            } else {
                Toast.makeText(
                        this,
                        "Для Arduino нужно разрешение на доступ к устройствам поблизости.",
                        Toast.LENGTH_LONG,
                    )
                    .show()
            }
        }
        if (code == 12 && signedIn) {
            val granted = results.firstOrNull() == PackageManager.PERMISSION_GRANTED
            prefs.edit().putBoolean("alerts", granted).apply()
            alarm = false
            if (!granted) Toast.makeText(this, "Уведомления выключены", Toast.LENGTH_SHORT).show()
            if (signedIn && tab == 2) drawStation()
        }
    }

    @Deprecated("Platform back dispatch")
    override fun onBackPressed() {
        if (signedIn && roomsLoaded && tab != 0) {
            tab = 0
            drawStation()
        } else super.onBackPressed()
    }
}
