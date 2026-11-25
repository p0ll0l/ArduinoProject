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
    private lateinit var ui: ScreenKit
    private lateinit var account: Session
    private var profile: LocalProfile? = null
    private var history: History? = null
    private val db: History
        get() = checkNotNull(history)

    private lateinit var mock: MockClimateSource
    private var arduinoLink: ArduinoLink? = null
    private var arduinoAddress: String? = null
    private var arduinoName = "Arduino"
    private val sourceId: String
        get() = arduinoAddress?.let { "arduino:$it" } ?: mock.sourceId

    private val isDemo: Boolean
        get() = arduinoAddress == null

    private val sourceLabel: String
        get() = if (isDemo) "Демостанция" else arduinoName

    private val bluetooth: BluetoothAdapter?
        get() = getSystemService(BluetoothManager::class.java)?.adapter

    private val mainHandler = Handler(Looper.getMainLooper())
    private var connectionStatus = "Подключаемся к Arduino…"
    private var updateConnection: ((String) -> Unit)? = null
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
    private var lastQuery = 0L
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
        if (signedIn && tab != 0) {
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
            mock =
                MockClimateSource(
                    prefs.getBoolean("battery", false),
                    prefs.getBoolean("relay", false),
                )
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
        if (previous != null) {
            worker.execute { previous.close() }
            getSystemService(NotificationManager::class.java).cancel(11)
        }
    }

    private fun stopSource() {
        generation++
        mainHandler.removeCallbacksAndMessages(null)
        if (::mock.isInitialized) mock.stop()
        arduinoLink?.stop()
        arduinoLink = null
    }

    private fun startSource() {
        stopSource()
        val turn = generation
        val address = arduinoAddress
        val activeSource = sourceId
        val activeHistory = db
        val simulator = mock
        connectionStatus = "Подключаемся к Arduino…"
        drawStation()
        worker.execute {
            val saved = runCatching {
                if (address == null) {
                    activeHistory.prepareDemo(simulator, System.currentTimeMillis())
                    null
                } else activeHistory.latestArduino(activeSource)
            }
            runOnUiThread {
                if (!isCurrent(turn)) return@runOnUiThread
                if (saved.isFailure) {
                    setConnectionMessage("Не удалось открыть историю датчиков.")
                    return@runOnUiThread
                }
                val reading = saved.getOrNull()
                if (reading != null && reading.time >= (last?.time ?: Long.MIN_VALUE)) {
                    last = reading
                    updateLive?.invoke(reading)
                }
                if (address == null) mock.start { receive(it, demo = true) }
                else connectArduino(turn, address, activeSource)
            }
        }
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
        setConnectionMessage("Подключаемся к Arduino…")
        arduinoLink =
            ArduinoLink(
                    applicationContext,
                    device,
                    activeSource,
                    checkNotNull(profile).databaseName,
                    onConnected = {
                        if (isCurrent(turn))
                            setConnectionMessage("Bluetooth подключён. Ждём пакет Arduino…")
                    },
                    onReading = { reading ->
                        if (isCurrent(turn)) {
                            setConnectionMessage("Принимаем данные Arduino")
                            receive(reading, demo = false)
                        }
                    },
                    onDisconnected = { message, retry ->
                        if (isCurrent(turn)) {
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

    private fun receive(r: Reading, demo: Boolean) {
        if (!signedIn || !foreground) return
        if (account.activeProfile() != profile) {
            signOut()
            return
        }
        if (demo) {
            val activeHistory = db
            val activeSource = sourceId
            worker.execute { activeHistory.add(activeSource, r) }
        }
        if (r.time >= (last?.time ?: Long.MIN_VALUE)) {
            last = r
            updateLive?.invoke(r)
            if (demo || System.currentTimeMillis() - r.time in 0..10_000) checkThreshold(r)
        }
        val interval = if ((stats?.count ?: 0L) == 0L) 2_000 else 30_000
        if (tab == 1 && SystemClock.elapsedRealtime() - lastQuery >= interval) fetch()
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
                    .setContentTitle("$sourceLabel • превышен порог")
                    .setContentText(number(r.temperature) + " °C  ·  " + number(r.humidity) + " %")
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
        val activeSource = sourceId
        val activeHistory = db
        lastQuery = SystemClock.elapsedRealtime()
        worker.execute {
            val result =
                activeHistory.summary(
                    activeSource,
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
            body.put(
                hero("Гостиная", "МОЙ ДОМ", if (isDemo) "●  Демостанция" else "Arduino"),
                -1,
                126,
            )
            body.gap(18)
            val section = row()
            section.put(
                label(if (isDemo) "Сейчас" else "Последний замер", 20f, ink, true),
                0,
                -2,
                1f,
            )
            val time = label(if (isDemo) "Получаем данные…" else "—", 12f, muted)
            section.put(time, -2)
            body.put(section)
            body.gap(9)
            val metrics = row()
            fun metricCard(m: Metric): Pair<LinearLayout, TextView> {
                val temp = m == Metric.TEMP
                val accent = if (temp) terra else lake
                val tile =
                    panel(if (temp) color("#F8EBDD") else color("#E4EFF0"), 17, null).apply {
                        pad(13)
                    }
                tile.put(
                    icon(
                        if (temp) "temp" else "drop",
                        accent,
                        if (temp) color("#F0D9C4") else color("#CFE3E5"),
                        18,
                    ),
                    31,
                    31,
                )
                tile.gap(10)
                tile.put(label(m.label, 13f, accent, true))
                tile.gap(5)
                val value = label("—", 29f, ink, true)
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
            body.gap(18)
            val head = row()
            head.put(label("Оборудование", 20f, ink, true), 0, -2, 1f)
            body.put(head)
            body.gap(9)
            val tile = panel().apply { pad(14) }
            val mode = label("—", 13f, pine, true)
            val relay = label("—", 13f, pine, true)
            if (isDemo) {
                tile.put(equipmentRow("bolt", "Питание", "Источник станции", mode))
                tile.gap(12)
                tile.rule()
                tile.gap(12)
                tile.put(equipmentRow("chip", "Реле", "Демонстрационное", relay))
            } else {
                tile.put(equipmentRow("chip", sourceLabel, "Bluetooth Classic"))
                tile.gap(8)
                val status = label(connectionStatus, 13f, muted)
                tile.put(status)
                updateConnection = { status.text = it }
            }
            tile.setOnClickListener {
                authorized {
                    tab = 2
                    drawStation()
                }
            }
            body.put(tile)
            updateLive = { r ->
                time.text = dateText(r.time, if (isDemo) "HH:mm:ss" else "d MMM, HH:mm:ss")
                t.text = r.temperature?.let { number(it) + " °C" } ?: "—"
                h.text = r.humidity?.let { number(it) + " %" } ?: "—"
                if (isDemo) {
                    mode.text = if (r.battery == true) "Аккумулятор" else "Сеть"
                    relay.text = if (r.relay == true) "Включено" else "Выключено"
                }
            }
        }

    private fun analytics() =
        with(ui) {
            body.put(small(if (isDemo) "ДЕМОСТАНЦИЯ" else "ARDUINO"))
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
            body.put(
                tabs(listOf("Температура", "Влажность"), metric.ordinal) { i ->
                    authorized {
                        metric = Metric.entries[i]
                        stats = null
                        drawStation()
                    }
                }
            )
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
                    outputs[i].text = number(v) + " " + metric.unit
                }
                count.text = "Измерений за период: " + s.count
                plot.summary = s
                plot.contentDescription = metric.label + ", " + caption
                plot.invalidate()
                plot.onSelect = { index ->
                    hint.text =
                        if (index == null) caption
                        else
                            dateText(
                                s.start + index * (s.end - s.start) / s.buckets.size,
                                "d MMM, HH:mm",
                            ) + "   ·   " + number(s.buckets[index]) + " " + metric.unit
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
            if (isDemo) {
                info.put(equipmentRow("chip", "Демостанция", "Arduino Nano  ·  DHT22"))
                info.gap(12)
                info.put(
                    label("Показания и ответы реле создаёт симулятор на телефоне.", 14f, muted)
                )
            } else {
                info.put(equipmentRow("chip", sourceLabel, "Bluetooth Classic  ·  SPP"))
                info.gap(12)
                val status = label(connectionStatus, 14f, muted)
                info.put(status)
                updateConnection = { status.text = it }
            }
            info.gap(12)
            info.put(
                action(if (isDemo) "Подключить Arduino" else "Выбрать Arduino") {
                    authorized { chooseArduino() }
                }
            )
            if (!isDemo) {
                info.gap(8)
                info.put(
                    action("Переподключиться", Color.WHITE, pine) { authorized { startSource() } }
                )
                info.gap(8)
                info.put(
                    action("Перейти в деморежим", Color.WHITE, pine) {
                        authorized { changeStation(null) }
                    }
                )
            }
            body.put(info)
            body.gap(18)
            var renderRelay: ((Boolean) -> Unit)? = null
            if (isDemo) {
                body.put(label("Управление", 20f, ink, true))
                body.gap(9)
                val controls = panel()
                val sw =
                    Switch(this@MainActivity).apply {
                        contentDescription = "Демонстрационное реле"
                        isChecked = prefs.getBoolean("relay", false)
                    }
                controls.put(equipmentRow("wave", "Реле", "Имитировать переключение", sw))
                controls.gap(13)
                controls.rule()
                controls.gap(13)
                controls.put(label("Источник питания", 14f, ink, true))
                controls.gap(8)
                controls.put(
                    tabs(listOf("Сеть", "Аккумулятор"), if (mock.battery) 1 else 0) { i ->
                        authorized {
                            mock.battery = i == 1
                            prefs.edit().putBoolean("battery", mock.battery).apply()
                            mock.refresh()
                            drawStation()
                        }
                    }
                )
                controls.gap(8)
                controls.put(
                    label(
                        if (mock.battery) "Измерение раз в минуту"
                        else "Измерение каждые 2 секунды",
                        12.5f,
                        muted,
                    )
                )
                body.put(controls)
                sw.setOnCheckedChangeListener { _, on ->
                    authorized {
                        mock.setRelay(on)
                        prefs.edit().putBoolean("relay", on).apply()
                    }
                }
                renderRelay = { on -> sw.isChecked = on }
                body.gap(16)
            }
            val extra = panel()
            extra.put(label("Дополнительные датчики", 16f, ink, true))
            extra.gap(10)
            val extraValue = label("—", 13f, muted)
            extra.put(extraValue)
            body.put(extra)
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
                    "Свет: " +
                        (r.light?.toString() ?: "—") +
                        " / 1023    ·    CO: " +
                        (r.coRaw?.let { "$it / 1023" } ?: "датчик отключён")
                r.relay?.let { renderRelay?.invoke(it) }
            }
        }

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
        if (signedIn && tab != 0) {
            tab = 0
            drawStation()
        } else super.onBackPressed()
    }
}
