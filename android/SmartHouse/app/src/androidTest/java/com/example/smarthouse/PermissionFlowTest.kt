package com.example.smarthouse

import android.Manifest
import android.app.NotificationManager
import android.bluetooth.BluetoothManager
import android.content.Context
import android.content.pm.PackageManager.PERMISSION_DENIED
import android.content.pm.PackageManager.PERMISSION_GRANTED
import android.os.SystemClock
import androidx.test.core.app.ActivityScenario
import androidx.test.espresso.Espresso.onView
import androidx.test.espresso.action.ViewActions.click
import androidx.test.espresso.action.ViewActions.scrollTo
import androidx.test.espresso.assertion.ViewAssertions.matches
import androidx.test.espresso.matcher.ViewMatchers.isChecked
import androidx.test.espresso.matcher.ViewMatchers.isDisplayed
import androidx.test.espresso.matcher.ViewMatchers.isNotChecked
import androidx.test.espresso.matcher.ViewMatchers.withContentDescription
import androidx.test.espresso.matcher.ViewMatchers.withText
import androidx.test.ext.junit.runners.AndroidJUnit4
import androidx.test.filters.SdkSuppress
import androidx.test.platform.app.InstrumentationRegistry
import androidx.test.uiautomator.By
import androidx.test.uiautomator.UiDevice
import androidx.test.uiautomator.Until
import java.util.UUID
import java.util.regex.Pattern
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertTrue
import org.junit.Assume.assumeTrue
import org.junit.Test
import org.junit.runner.RunWith

@RunWith(AndroidJUnit4::class)
class PermissionFlowTest {
    private val instrumentation = InstrumentationRegistry.getInstrumentation()
    private val context = instrumentation.targetContext
    private val device = UiDevice.getInstance(instrumentation)
    private val station = context.getSharedPreferences("station", Context.MODE_PRIVATE)

    @Test
    @SdkSuppress(minSdkVersion = 31)
    fun denyingBluetoothKeepsDemoUsableAndGrantOpensDevicePicker() {
        assumeTrue(
            "Requires an Android device with a Bluetooth adapter",
            context.getSystemService(BluetoothManager::class.java)?.adapter != null,
        )
        val permission = Manifest.permission.BLUETOOTH_CONNECT
        withDemo(permission) {
            val connect = onView(withText("Подключить Arduino"))
            connect.perform(scrollTo(), click())
            choosePermission("deny")
            assertEquals(PERMISSION_DENIED, context.checkSelfPermission(permission))
            onView(withText("Демостанция")).check(matches(isDisplayed()))
            val relay = onView(withContentDescription("Демонстрационное реле"))
            relay.perform(scrollTo(), click()).check(matches(isChecked()))

            connect.perform(scrollTo(), click())
            choosePermission("allow")
            assertEquals(PERMISSION_GRANTED, context.checkSelfPermission(permission))
            val opensSetup = By.text(Pattern.compile("Сопряжение Arduino|Модуль Arduino"))
            assertTrue(
                "Arduino setup should open after granting permission",
                device.wait(Until.hasObject(opensSetup), 5_000),
            )
            device.pressBack()
        }
    }

    @Test
    @SdkSuppress(minSdkVersion = 33)
    fun denyingNotificationsTurnsAlertsOffAndGrantRestoresThresholdAlerts() {
        val permission = Manifest.permission.POST_NOTIFICATIONS
        val notifications = context.getSystemService(NotificationManager::class.java)
        withDemo(permission) {
            val toggle = onView(withContentDescription("Уведомления о порогах"))
            toggle.perform(scrollTo(), click())
            choosePermission("deny")
            assertEquals(PERMISSION_DENIED, context.checkSelfPermission(permission))
            toggle.check(matches(isNotChecked()))
            assertFalse(station.getBoolean("alerts", false))
            val deniedAt = System.currentTimeMillis()
            val source = MockClimateSource(false, false).sourceId
            History(context).use { history ->
                val countBefore = history.summary(source, Metric.TEMP, Period.DAY_VIEW, deniedAt).count
                assertTrue("The demo should keep storing readings after denial", waitFor {
                    val now = System.currentTimeMillis()
                    history.summary(source, Metric.TEMP, Period.DAY_VIEW, now).count > countBefore
                })
            }
            assertTrue(notifications.activeNotifications.isEmpty())

            toggle.perform(scrollTo(), click())
            choosePermission("allow")
            assertEquals(PERMISSION_GRANTED, context.checkSelfPermission(permission))
            toggle.check(matches(isChecked()))
            assertTrue("A demo reading above the threshold should post an alert", waitFor {
                notifications.activeNotifications.any { it.notification.channelId == "climate" }
            })
        }
    }

    private fun withDemo(permission: String, test: () -> Unit) {
        val session = Session(context)
        assumeTrue("Requires a fresh test installation", session.owner == null && station.all.isEmpty())
        assertEquals(
            "Start with a fresh install before testing runtime permissions",
            PERMISSION_DENIED,
            context.checkSelfPermission(permission),
        )
        val owner = "QA Permissions"
        try {
            session.enter(owner, UUID.randomUUID().toString(), true)
            check(station.edit().putFloat("tempLimit", -40f).commit())
            ActivityScenario.launch(MainActivity::class.java).use {
                onView(withContentDescription("Устройство")).perform(click())
                test()
            }
        } finally {
            if (session.owner == owner) {
                context.getSystemService(NotificationManager::class.java).cancelAll()
                context.deleteSharedPreferences("local_account")
                context.deleteSharedPreferences("station")
                context.deleteDatabase("climate.db")
            }
        }
    }

    private fun choosePermission(choice: String) {
        val resourceId = Pattern.compile(
            "(com\\.android|com\\.google\\.android)\\.permissioncontroller:id/permission_${choice}_button"
        )
        val button = device.wait(
            Until.findObject(By.res(resourceId)),
            5_000,
        )
        assertNotNull("System permission dialog did not offer $choice", button)
        button!!.click()
        device.waitForIdle()
        instrumentation.waitForIdleSync()
    }

    private fun waitFor(check: () -> Boolean): Boolean {
        val deadline = SystemClock.elapsedRealtime() + 10_000
        do {
            if (check()) return true
            SystemClock.sleep(100)
        } while (SystemClock.elapsedRealtime() < deadline)
        return false
    }
}
