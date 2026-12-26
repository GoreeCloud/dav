// SPDX-License-Identifier: GPL-3.0-only
package com.goreecloud.dav.connect

import android.Manifest
import android.content.ContentUris
import android.content.Intent
import android.provider.CalendarContract.Calendars
import android.provider.CalendarContract.Events
import android.view.KeyEvent
import androidx.core.content.contentValuesOf
import androidx.test.platform.app.InstrumentationRegistry
import androidx.test.rule.GrantPermissionRule
import androidx.test.uiautomator.By
import androidx.test.uiautomator.UiDevice
import androidx.test.uiautomator.UiObject2
import androidx.test.uiautomator.Until
import com.goreecloud.dav.connect.engine.DeviceLogin
import com.goreecloud.ui.material3.GoreeScreenshotMode
import kotlinx.coroutines.runBlocking
import org.json.JSONObject
import org.junit.After
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Before
import org.junit.Rule
import org.junit.Test
import java.time.Instant
import java.util.Base64

/** A person's way through the whole app, with the real DAV server. Made-up data only. */
class FirstStartTest {
    @get:Rule
    val allowed: GrantPermissionRule = GrantPermissionRule.grant(
        Manifest.permission.READ_CALENDAR, Manifest.permission.WRITE_CALENDAR, Manifest.permission.READ_CONTACTS, Manifest.permission.WRITE_CONTACTS)

    private val instrumentation = InstrumentationRegistry.getInstrumentation()
    private val app = instrumentation.targetContext.applicationContext as ConnectApp
    private val device = UiDevice.getInstance(instrumentation)
    private val server = JSONObject(String(Base64.getUrlDecoder().decode(InstrumentationRegistry.getArguments().getString("dav")!!)))

    @Before
    @After
    fun clean() {
        runBlocking { app.signOut(true) }
        app.steps.tipsDone = false
        app.steps.server = ""
    }

    private fun open() = app.startActivity(Intent(app, MainActivity::class.java).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK or Intent.FLAG_ACTIVITY_CLEAR_TASK))
    private fun find(text: String, seconds: Long = 15): UiObject2 = device.wait(Until.findObject(By.text(text)), seconds * 1_000) ?: throw AssertionError("“$text” is not on the screen")
    private fun tap(text: String) = find(text).click()
    private fun tapSpoken(text: String) = (device.wait(Until.findObject(By.desc(text)), 15_000) ?: throw AssertionError("“$text” is not on the screen")).click()

    /** On a real phone the keyboard and the buttons once left no room for the password. */
    @Test
    fun theKeyboardLeavesRoomForThePassword() {
        open()
        tap("Use a device password instead")
        tapSpoken("Your name on this server")
        Thread.sleep(1_500)
        device.pressKeyCode(KeyEvent.KEYCODE_TAB)
        tapSpoken("Device password")
    }

    @Test
    fun aWrongAddressIsExplained() {
        open()
        find("Your calendar and contacts, always with you")
        val field = device.wait(Until.findObject(By.clazz("android.widget.EditText")), 5_000)
        field.text = "http://dav.example.com/x"
        device.waitForIdle()
        tap("Continue with GoreeCloud")
        find("This address cannot be used. It looks like dav.example.com.")
        tap("Use a device password instead")
        find("Sign in with a device password")
        assertNull(app.connect.login)
    }

    @Test
    fun fromSigningInToAnEventOnTheServerAndOut() {
        // Signing in itself needs HTTPS. SignInTest covers it, here the login is just there.
        val login = DeviceLogin(server.getString("url").trimEnd('/'), "cleo", server.getString("cleo"), "phone", Instant.now().plusSeconds(9_000_000))
        runBlocking {
            app.connect.signedIn(login)
            assertNull(app.look())
        }
        open()
        find("What should be on this phone?")
        find("Calendar, you can only look")
        tap("Old calendar")
        tap("Continue")
        find("Let your calendar and people in")
        tap("Continue")
        find("It keeps itself up to date")
        tap("Finish")
        find("Everything is here", 60)
        tap("Show me around")
        for (title in listOf("Tap the ring to sync now", "Switch off what you do not need")) {
            find(title)
            tap("Got it")
        }
        find("See what came and went")
        tap("Done")
        find("Everything is up to date", 30)
        find("Not on this phone")
        assertTrue(app.steps.setupDone && app.steps.tipsDone)

        val calendar = app.contentResolver.query(Calendars.CONTENT_URI, arrayOf(Calendars._ID), "${Calendars.CALENDAR_DISPLAY_NAME}='Family'", null, null)!!.use { it.moveToFirst(); it.getLong(0) }
        val event = app.contentResolver.insert(Events.CONTENT_URI, contentValuesOf(
            Events.CALENDAR_ID to calendar, Events.TITLE to "Dentist", Events.DTSTART to 1_800_028_800_000L, Events.DTEND to 1_800_032_400_000L, Events.EVENT_TIMEZONE to "America/Chicago"))
        assertNotNull(event)
        tapSpoken("Sync now")
        val done = System.currentTimeMillis() + 60_000
        while (app.connect.history().sumOf { it.sent.added } == 0 && System.currentTimeMillis() < done) Thread.sleep(500)
        assertEquals(1, app.connect.history().sumOf { it.sent.added })
        tap("Activity")
        find("1 event sent")
        tap("Settings")
        find("Cleo")
        device.findObject(By.scrollable(true)).fling(androidx.test.uiautomator.Direction.DOWN)
        tap("Sign out of this phone")
        find("Sign out of this phone?")
        tap("Sign out")
        // The made-up server has no HTTPS, so the app does not send the password there.
        find("Your server cannot be reached")
        tap("Sign out anyway")
        find("Your calendar and contacts, always with you", 30)
        assertNull(app.connect.login)
        // Android removes the calendars of a removed account a moment later.
        fun left() = app.contentResolver.query(ContentUris.withAppendedId(Calendars.CONTENT_URI, calendar), arrayOf(Calendars._ID), null, null, null)!!.use { it.count }
        repeat(60) { if (left() > 0) Thread.sleep(500) }
        assertEquals(0, left())
    }

    @Test
    fun screenshotsStartBlocked() {
        app.getSharedPreferences("goree_screenshots", 0).let { if (it.all.isEmpty()) assertEquals(GoreeScreenshotMode.Block, app.screenshots.choices.app) }
        open()
        find("Continue with GoreeCloud")
        assertEquals(GoreeScreenshotMode.Block, app.screenshots.choices.app)
    }
}
