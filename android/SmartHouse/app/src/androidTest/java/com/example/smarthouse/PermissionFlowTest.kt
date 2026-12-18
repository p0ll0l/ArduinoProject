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

    @Test
    @SdkSuppress(minSdkVersion = 31)
    fun denyingBluetoothKeepsAppUsableAndGrantOpensDevicePicker() {
        assumeTrue(
            "Requires an Android device with a Bluetooth adapter",
            context.getSystemService(BluetoothManager::class.java)?.adapter != null,
        )
        val permission = Manifest.permission.BLUETOOTH_CONNECT
        withProfile(permission) { _ ->
            assertTrue(device.wait(Until.hasObject(By.text("Подключить Arduino").enabled(true)), 10_000))
            val connect = onView(withText("Подключить Arduino"))
            connect.perform(scrollTo(), click())
            choosePermission(permission, grant = false)
            onView(withContentDescription("Обзор")).perform(click())
            onView(withText("Гостиная")).check(matches(isDisplayed()))
            onView(withContentDescription("Устройство")).perform(click())

            connect.perform(scrollTo(), click())
            choosePermission(permission, grant = true)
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
    fun denyingNotificationsKeepsAlertsOffAndGrantEnablesThem() {
        val permission = Manifest.permission.POST_NOTIFICATIONS
        val notifications = context.getSystemService(NotificationManager::class.java)
        withProfile(permission) { profile ->
            val station = context.getSharedPreferences(profile.preferencesName, Context.MODE_PRIVATE)
            val toggle = onView(withContentDescription("Уведомления о порогах"))
            toggle.perform(scrollTo(), click())
            choosePermission(permission, grant = false)
            toggle.check(matches(isNotChecked()))
            assertFalse(station.getBoolean("alerts", false))
            assertTrue(notifications.activeNotifications.isEmpty())

            toggle.perform(scrollTo(), click())
            choosePermission(permission, grant = true)
            toggle.check(matches(isChecked()))
            assertTrue(station.getBoolean("alerts", false))
        }
    }

    private fun withProfile(permission: String, test: (LocalProfile) -> Unit) {
        val session = Session(context)
        val accounts = context.getSharedPreferences("local_account", Context.MODE_PRIVATE)
        assumeTrue("Requires a fresh test installation", accounts.all.isEmpty())
        assertEquals(
            "Start with a fresh install before testing runtime permissions",
            PERMISSION_DENIED,
            context.checkSelfPermission(permission),
        )
        val profile = session.enter("QA Permissions", UUID.randomUUID().toString(), true)
        try {
            ActivityScenario.launch(MainActivity::class.java).use {
                onView(withContentDescription("Устройство")).perform(click())
                test(profile)
            }
        } finally {
            context.getSystemService(NotificationManager::class.java).cancelAll()
            context.deleteSharedPreferences(profile.preferencesName)
            context.deleteDatabase(profile.databaseName)
            context.deleteSharedPreferences("local_account")
        }
    }

    private fun choosePermission(permission: String, grant: Boolean) {
        val choice = if (grant) "allow" else "deny"
        val expected = if (grant) PERMISSION_GRANTED else PERMISSION_DENIED
        val resourceId = Pattern.compile(
            "(com\\.android|com\\.google\\.android)\\.permissioncontroller:id/permission_${choice}_button"
        )
        val button = device.wait(
            Until.findObject(By.res(resourceId)),
            5_000,
        )
        assertNotNull("System permission dialog did not offer $choice", button)
        button!!.click()
        assertTrue("System permission dialog did not close", device.wait(Until.gone(By.res(resourceId)), 5_000))

        // The permission controller can apply the change after its button is clicked.
        val deadline = SystemClock.elapsedRealtime() + 5_000
        while (context.checkSelfPermission(permission) != expected && SystemClock.elapsedRealtime() < deadline) {
            SystemClock.sleep(50)
        }
        assertEquals("Permission state after $choice", expected, context.checkSelfPermission(permission))
        device.waitForIdle()
        instrumentation.waitForIdleSync()
    }
}
