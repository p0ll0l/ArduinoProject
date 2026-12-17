package com.example.smarthouse

import android.annotation.SuppressLint
import android.bluetooth.BluetoothDevice
import android.bluetooth.BluetoothSocket
import android.content.Context
import android.database.sqlite.SQLiteException
import android.os.Handler
import android.os.Looper
import android.os.SystemClock
import java.io.IOException
import java.time.ZoneId
import java.util.UUID
import java.util.concurrent.Executors
import java.util.concurrent.RejectedExecutionException
import java.util.concurrent.TimeUnit

/** Receives frames off the UI thread and releases a blocking RFCOMM read when stopped. */
internal class ArduinoLink(
    private val context: Context,
    private val device: BluetoothDevice,
    private val sourceId: String,
    private val databaseName: String,
    private val onConnected: () -> Unit,
    private val onArchiveStarted: () -> Unit,
    private val onArchiveFinished: (Int, String?) -> Unit,
    private val onReading: (RoomReading) -> Unit,
    private val onRelayState: (Int, RelayState?) -> Unit,
    private val onRelayChange: (RelayChange) -> Unit,
    private val onDisconnected: (String, Boolean) -> Unit,
) {
    private val main = Handler(Looper.getMainLooper())
    private val timer = Executors.newSingleThreadScheduledExecutor()
    private val relayWorker = Executors.newSingleThreadScheduledExecutor()
    @Volatile private var closed = false
    @Volatile private var socket: BluetoothSocket? = null
    @Volatile private var relayClient: RelayClient? = null

    fun start() {
        Thread(::run, "arduino-rfcomm").start()
    }

    fun stop() {
        closed = true
        closeSocket()
        timer.shutdownNow()
        relayWorker.shutdownNow()
    }

    fun changeRelay(channel: Int, command: String): Boolean {
        val client = relayClient ?: return false
        return try {
            relayWorker.execute {
                relayIo {
                    val result = client.change(channel, command)
                    when (result) {
                        is RelayChange.Confirmed ->
                            deliverRelay(client) { onRelayState(channel, result.state) }
                        is RelayChange.Uncertain ->
                            deliverRelay(client) { onRelayState(channel, result.current) }
                        is RelayChange.Rejected -> Unit
                    }
                    deliverRelay(client) { onRelayChange(result) }
                }
            }
            true
        } catch (_: RejectedExecutionException) {
            false
        }
    }

    private fun relayIo(action: () -> Unit) {
        try {
            action()
        } catch (_: IOException) {
            closeSocket()
        } catch (_: InterruptedException) {
            Thread.currentThread().interrupt()
        }
    }

    private fun closeSocket() {
        try {
            socket?.close()
        } catch (_: IOException) {
            // A broken link can already be closed by the Bluetooth stack.
        }
    }

    private fun deliver(action: () -> Unit) {
        main.post { if (!closed) action() }
    }

    private fun deliverRelay(client: RelayClient, action: () -> Unit) {
        deliver { if (relayClient === client) action() }
    }

    @SuppressLint("MissingPermission")
    private fun run() {
        try {
            val link = device.createRfcommSocketToServiceRecord(SPP_UUID)
            socket = link
            if (closed) return
            val timeout = timer.schedule({ closeSocket() }, 12, TimeUnit.SECONDS)
            try {
                link.connect()
            } finally {
                timeout.cancel(false)
            }
            if (closed) return
            History(context, databaseName).use { history ->
                val output = link.outputStream
                val writeLock = Any()
                fun send(command: String) =
                    synchronized(writeLock) {
                        output.write(command.toByteArray(Charsets.US_ASCII))
                        output.flush()
                    }
                val relays = RelayClient(::send)
                val archive =
                    ArduinoArchiveSync(
                        SystemClock::elapsedRealtime,
                        onBegin = { deliver(onArchiveStarted) },
                        onEnd = { newRecords, fallbackReason ->
                            send(ArduinoProtocol.READY)
                            deliver { onArchiveFinished(newRecords, fallbackReason) }
                        },
                    )
                timer.scheduleWithFixedDelay(
                    {
                        try {
                            if (!archive.checkTimeout() && archive.isLive) send(ArduinoProtocol.READY)
                        } catch (_: IOException) {
                            closeSocket()
                        }
                    },
                    1,
                    1,
                    TimeUnit.SECONDS,
                )
                deliver(onConnected)
                // Relay commands have their own replies and do not require READY or SD END.
                relayClient = relays
                var relayChannel = 1
                relayWorker.scheduleWithFixedDelay(
                    {
                        relayIo {
                            val channel = relayChannel
                            relayChannel = 3 - channel
                            val state = relays.read(channel)
                            if (state != null) deliverRelay(relays) { onRelayState(channel, state) }
                        }
                    },
                    1,
                    2,
                    TimeUnit.SECONDS,
                )
                ArduinoProtocol.receive(
                    link.inputStream,
                    ZoneId.systemDefault(),
                    System::currentTimeMillis,
                    save = { packet ->
                        if (closed) throw IOException("Connection stopped")
                        history.saveArduino(sourceId, packet)
                    },
                    send = ::send,
                    onSaved = { reading -> deliver { onReading(reading) } },
                    onRelay = relays::accept,
                    archive = archive,
                )
            }
            deliver { onDisconnected("Связь прервана. Повтор через 3 с.", true) }
        } catch (_: ArduinoRecordConflict) {
            deliver { onDisconnected("Arduino повторно использовал ID с другими данными.", false) }
        } catch (_: SQLiteException) {
            deliver { onDisconnected("Не удалось сохранить пакет Arduino.", false) }
        } catch (_: SecurityException) {
            deliver { onDisconnected("Разреши доступ к устройствам поблизости.", false) }
        } catch (_: IOException) {
            deliver { onDisconnected("Нет связи с Arduino. Повтор через 3 с.", true) }
        } catch (e: RejectedExecutionException) {
            if (!closed) throw e
        } finally {
            relayClient = null
            relayWorker.shutdownNow()
            closeSocket()
            timer.shutdownNow()
        }
    }

    private companion object {
        val SPP_UUID: UUID = UUID.fromString("00001101-0000-1000-8000-00805f9b34fb")
    }
}
