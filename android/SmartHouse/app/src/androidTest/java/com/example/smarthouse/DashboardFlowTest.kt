package com.example.smarthouse

import android.os.SystemClock
import android.view.View
import androidx.test.core.app.ActivityScenario
import androidx.test.espresso.Espresso.onView
import androidx.test.espresso.NoMatchingViewException
import androidx.test.espresso.action.ViewActions.*
import androidx.test.espresso.assertion.ViewAssertions.matches
import androidx.test.espresso.matcher.ViewMatchers.*
import androidx.test.ext.junit.runners.AndroidJUnit4
import androidx.test.platform.app.InstrumentationRegistry
import java.time.ZoneId
import java.util.UUID
import org.hamcrest.CoreMatchers.allOf
import org.hamcrest.CoreMatchers.startsWith
import org.hamcrest.Matcher
import org.junit.Assert.assertTrue
import org.junit.Assume.assumeTrue
import org.junit.Test
import org.junit.runner.RunWith

@RunWith(AndroidJUnit4::class)
class DashboardFlowTest {
    private fun awaitVisible(matcher: Matcher<View>, timeout: Long = 15000) {
        val start = SystemClock.elapsedRealtime()
        while (true) {
            try {
                onView(matcher).check(matches(isDisplayed()))
                return
            } catch (e: NoMatchingViewException) {
                if (SystemClock.elapsedRealtime() - start > timeout) throw e
            }
            SystemClock.sleep(120)
        }
    }

    @Test
    fun labelsUnavailableReadingsAndAnalogUnits() {
        val ctx = InstrumentationRegistry.getInstrumentation().targetContext
        val session = Session(ctx)
        assumeTrue("Requires a test installation without existing profiles", session.owner == null)
        val profile = session.enter("QA Sensors", UUID.randomUUID().toString(), register = true)
        try {
            val now = System.currentTimeMillis()
            val packet = checkNotNull(
                ArduinoProtocol.parse(
                    "DATA:12-7;T:NA;H:NA;L:0;CO:1023;DT:NO_RTC",
                    now,
                    ZoneId.systemDefault(),
                )
            )
            History(ctx, profile.databaseName).use {
                assertTrue(it.saveArduino("qa", packet) is ArduinoSave.New)
            }
            ActivityScenario.launch(MainActivity::class.java).use {
                val rooms = allOf(withText("Комнаты"), isEnabled())
                awaitVisible(rooms)
                onView(rooms).perform(click())
                onView(withText("Без комнаты")).perform(click())
                awaitVisible(withText(startsWith("Время замера неизвестно. Принято ")))
                awaitVisible(withContentDescription("Температура недоступна. Открыть историю"))
                awaitVisible(withContentDescription("Влажность недоступна. Открыть историю"))
                onView(withContentDescription("Угарный газ MQ-7: 1023 отсч. АЦП. Открыть историю"))
                    .perform(scrollTo(), click())
                awaitVisible(withText("Угарный газ · MQ-7"))
                onView(withText("Свет")).perform(scrollTo(), click())
                awaitVisible(withText("Освещённость"))
                onView(withContentDescription("Устройство")).perform(click())
                onView(withText("Свет: 0 отсч. АЦП\nMQ-7: 1023 отсч. АЦП"))
                    .perform(scrollTo())
                    .check(matches(isDisplayed()))
            }
        } finally {
            ctx.deleteSharedPreferences(profile.preferencesName)
            ctx.deleteDatabase(profile.databaseName)
            ctx.deleteSharedPreferences("local_account")
        }
    }

    /** Run this end-to-end test on a fresh emulator. A pre-existing user profile is respected. */
    @Test
    fun createRoomBrowseEmptyHistoryAndSwitchProfiles() {
        val ctx = InstrumentationRegistry.getInstrumentation().targetContext
        assumeTrue("Requires a new installation without a user profile", Session(ctx).owner == null)
        val password = UUID.randomUUID().toString()
        val account = "QA Home"
        val profiles = mutableListOf<LocalProfile>()
        try {
            ActivityScenario.launch(MainActivity::class.java).use {
                val submit =
                    allOf(
                        isAssignableFrom(android.widget.Button::class.java),
                        withText("Создать профиль"),
                    )
                onView(withHint("Ваше имя")).perform(replaceText(account), closeSoftKeyboard())
                onView(withHint("От 8 символов")).perform(replaceText("123"), closeSoftKeyboard())
                onView(submit).perform(scrollTo(), click())
                awaitVisible(withText("Пароль должен содержать от 8 до 256 символов."))
                onView(withHint("От 8 символов"))
                    .perform(replaceText(password), closeSoftKeyboard())
                onView(submit).perform(scrollTo(), click())
                awaitVisible(withText("Гостиная"), 45000)
                profiles.add(checkNotNull(Session(ctx).activeProfile()))
                val roomButton = allOf(withText("Комнаты"), isEnabled())
                awaitVisible(roomButton)
                onView(roomButton).perform(scrollTo(), click())
                onView(withText("Добавить комнату")).perform(click())
                onView(withHint("Например, спальня или зал"))
                    .perform(replaceText("Спальня"), closeSoftKeyboard())
                onView(withText("Добавить")).perform(click())
                awaitVisible(withText("Комната: Спальня"))
                awaitVisible(withText("В этой комнате пока нет показаний."))
                onView(withContentDescription("История")).perform(click())
                awaitVisible(withText("За этот период ещё нет показаний"))
                onView(withText("Неделя")).perform(click())
                onView(allOf(withText("Влажность"), isAssignableFrom(android.widget.Button::class.java)))
                    .perform(scrollTo(), click())
                onView(withText(startsWith("Измерений за период: "))).perform(scrollTo())
                awaitVisible(withText("Измерений за период: 0"))
                onView(roomButton).perform(scrollTo(), click())
                onView(withText("Гостиная")).perform(click())
                awaitVisible(withText("Комната: Гостиная"))
                onView(roomButton).perform(scrollTo(), click())
                onView(withText("Спальня")).perform(click())
                awaitVisible(withText("Комната: Спальня"))
                onView(withContentDescription("Устройство")).perform(click())
                awaitVisible(withText("Подключить Arduino"))
                onView(withContentDescription("Профиль")).perform(click())
                onView(withText("Выйти")).perform(click())
                awaitVisible(withHint("Пароль профиля"))
                onView(withText("Создать новый профиль")).perform(scrollTo(), click())
                awaitVisible(withHint("От 8 символов"))
                onView(withText("Вернуться ко входу")).perform(scrollTo(), click())
                awaitVisible(withHint("Пароль профиля"))
                onView(withText("Создать новый профиль")).perform(scrollTo(), click())
                val secondPassword = UUID.randomUUID().toString()
                onView(withHint("Ваше имя")).perform(replaceText("QA Guest"), closeSoftKeyboard())
                onView(withHint("От 8 символов"))
                    .perform(replaceText(secondPassword), closeSoftKeyboard())
                onView(submit).perform(scrollTo(), click())
                awaitVisible(withText("Гостиная"), 45000)
                profiles.add(checkNotNull(Session(ctx).activeProfile()))
                awaitVisible(withText("Комната: Гостиная"))
                onView(withContentDescription("Профиль")).perform(click())
                onView(withText("Выйти")).perform(click())
                awaitVisible(withHint("Пароль профиля"))
                onView(withHint("Ваше имя")).perform(replaceText(account), closeSoftKeyboard())
                onView(withHint("Пароль профиля"))
                    .perform(replaceText("incorrect"), closeSoftKeyboard())
                onView(withText("Войти")).perform(scrollTo(), click())
                awaitVisible(withText("Проверьте имя и пароль."))
                onView(withHint("Пароль профиля"))
                    .perform(replaceText(password), closeSoftKeyboard())
                onView(withText("Войти")).perform(scrollTo(), click())
                awaitVisible(withText("Спальня"), 45000)
                assertTrue(Session(ctx).active())
                awaitVisible(withText("Комната: Спальня"))
            }
        } finally {
            // The test only runs when there are no existing profiles.
            if (Session(ctx).owner in listOf(account, "QA Guest")) {
                profiles.forEach {
                    ctx.deleteSharedPreferences(it.preferencesName)
                    ctx.deleteDatabase(it.databaseName)
                }
                ctx.deleteSharedPreferences("local_account")
            }
        }
    }
}
