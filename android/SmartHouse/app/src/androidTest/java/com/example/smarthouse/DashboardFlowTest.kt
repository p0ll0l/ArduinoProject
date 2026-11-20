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

    /** Run this end-to-end test on a fresh emulator. A pre-existing user profile is respected. */
    @Test
    fun createAccountViewAnalyticsChangeDeviceAndSignInAgain() {
        val ctx = InstrumentationRegistry.getInstrumentation().targetContext
        assumeTrue("Requires a new installation without a user profile", Session(ctx).owner == null)
        val password = UUID.randomUUID().toString()
        val account = "QA Home"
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
                onView(withContentDescription("История")).perform(click())
                awaitVisible(withText("Среднее за каждый час"))
                onView(withText("Неделя")).perform(click())
                onView(withText("Влажность")).perform(click())
                awaitVisible(withText("Среднее за каждые 6 часов"))
                onView(withText(startsWith("Измерений за период: "))).check(matches(isDisplayed()))
                onView(withContentDescription("Устройство")).perform(click())
                onView(withText("Аккумулятор")).perform(click())
                awaitVisible(withText("Измерение раз в минуту"))
                onView(withContentDescription("Демонстрационное реле")).perform(click())
                androidx.test.espresso.Espresso.pressBack()
                awaitVisible(withText("Включено"))
                onView(withContentDescription("Профиль")).perform(click())
                onView(withText("Выйти")).perform(click())
                awaitVisible(withHint("Пароль профиля"))
                onView(withHint("Пароль профиля"))
                    .perform(replaceText("incorrect"), closeSoftKeyboard())
                onView(withText("Войти")).perform(scrollTo(), click())
                awaitVisible(withText("Проверьте имя и пароль."))
                onView(withHint("Пароль профиля"))
                    .perform(replaceText(password), closeSoftKeyboard())
                onView(withText("Войти")).perform(scrollTo(), click())
                awaitVisible(withText("Гостиная"), 45000)
                assertTrue(Session(ctx).active())
            }
        } finally {
            // The guard above ensures cleanup applies only to the profile provisioned by this test.
            if (Session(ctx).owner == account) {
                ctx.deleteSharedPreferences("local_account")
                ctx.deleteSharedPreferences("station")
                ctx.deleteDatabase("climate.db")
            }
        }
    }
}
