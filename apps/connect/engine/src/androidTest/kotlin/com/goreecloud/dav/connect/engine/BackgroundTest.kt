// SPDX-License-Identifier: GPL-3.0-only
package com.goreecloud.dav.connect.engine

import android.Manifest
import android.accounts.AccountManager
import android.app.job.JobScheduler
import android.content.ContentResolver
import android.content.ContentUris
import android.content.Intent
import android.net.Uri
import android.os.ParcelFileDescriptor
import android.provider.CalendarContract
import android.provider.CalendarContract.Calendars
import android.provider.CalendarContract.Events
import android.provider.ContactsContract
import android.provider.ContactsContract.CommonDataKinds.StructuredName
import android.provider.ContactsContract.Data
import android.provider.ContactsContract.RawContacts
import androidx.core.content.contentValuesOf
import androidx.test.platform.app.InstrumentationRegistry
import androidx.test.rule.GrantPermissionRule
import com.goreecloud.dav.connect.engine.RemoteCollection.Kind
import kotlinx.coroutines.delay
import kotlinx.coroutines.runBlocking
import org.junit.After
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Before
import org.junit.Rule
import org.junit.Test
import java.io.IOException
import java.net.URI
import java.time.Instant
import java.util.concurrent.atomic.AtomicInteger

/** The whole app except its screens, on a real Android, with the real DAV server. Made-up data only. */
class BackgroundTest {
    @get:Rule
    val allowed: GrantPermissionRule = GrantPermissionRule.grant(
        Manifest.permission.READ_CALENDAR, Manifest.permission.WRITE_CALENDAR, Manifest.permission.READ_CONTACTS, Manifest.permission.WRITE_CONTACTS)

    private val context = InstrumentationRegistry.getInstrumentation().context
    private val resolver = context.contentResolver
    private val server get() = PhoneTest.server
    private val calendar = server.place(Kind.EVENTS)
    private val book = server.place(Kind.CONTACTS)
    private var there = listOf(calendar, book)
    private var looking: suspend () -> Unit = {}
    private val places = Places(context, null)
    private val conflicts = StoredConflicts(context, null)
    private val phone = AndroidPhone(context)
    private val connect = Connect(phone, Vault(context), places, conflicts,
        SignIn(URI("made-up:/signed-in"), allowLocalHttp = true)::signOut, find = { _, _ -> looking(); there })

    private fun login(device: String) =
        DeviceLogin(server.url.toString().trimEnd('/'), "anna", server.word(device), device, Instant.now().plusSeconds(9_000_000))

    @Before
    fun start() {
        phone.leave()
        Vault(context).write("login", null)
        Connect.here = connect
    }

    @After
    fun end() {
        Timing(context).rightAway = true
        Background.quiet = 60_000
        Background.stop(context)
        // A stopped sync still finishes its step, and that needs the files that are closed below.
        runBlocking { connect.rest() }
        Connect.here = null
        phone.leave()
        Vault(context).write("login", null)
        places.close()
        conflicts.close()
    }

    private fun ready(device: String = "phone") = runBlocking {
        connect.signedIn(login(device))
        assertNull(connect.look())
        there.forEach { connect.turnOn(it.address) }
        assertNull(connect.sync())
    }

    private fun one(uri: Uri, column: String, where: String): String? =
        resolver.query(uri, arrayOf(column), where, null, null)!!.use { if (it.moveToFirst()) it.getString(0) else null }

    private val calendarId get() = one(Calendars.CONTENT_URI, Calendars._ID, "${Calendars.NAME}='${calendar.address}'")
    private val bookAccount get() = AccountManager.get(context).getAccountsByType("com.goreecloud.dav.connect.book").singleOrNull()

    private fun writeEvent(title: String) = assertNotNull(resolver.insert(Events.CONTENT_URI, contentValuesOf(
        Events.CALENDAR_ID to calendarId!!.toLong(), Events.TITLE to title, Events.DTSTART to PhoneTest.TEN, Events.DTEND to PhoneTest.TEN + PhoneTest.HOUR,
        Events.EVENT_TIMEZONE to "America/Chicago")))

    private fun writeContact(name: String): Long {
        val id = ContentUris.parseId(resolver.insert(RawContacts.CONTENT_URI, contentValuesOf(
            RawContacts.ACCOUNT_NAME to bookAccount!!.name, RawContacts.ACCOUNT_TYPE to bookAccount!!.type))!!)
        resolver.insert(Data.CONTENT_URI, contentValuesOf(
            Data.RAW_CONTACT_ID to id, Data.MIMETYPE to StructuredName.CONTENT_ITEM_TYPE, StructuredName.GIVEN_NAME to name))
        return id
    }

    /** How many items the server has there. */
    private fun count(place: RemoteCollection): Int = runBlocking {
        server.connect("tablet").use { http ->
            val client = place.open(http)
            var found = 0
            client.listChanges(null).collect { if (it is at.bitfire.davdroid.resource.remote.CollectionSyncItem.ChangedMember) found++ }
            found
        }
    }

    private fun soon(what: String, seconds: Int = 150, isSo: () -> Boolean) {
        repeat(seconds) {
            if (isSo()) return
            Thread.sleep(1_000)
        }
        throw AssertionError("$what did not happen in $seconds seconds")
    }

    @Test
    fun whatIWriteReachesTheServerByItself() {
        ready()
        writeEvent("Dentist")
        soon("the event on the server") { count(calendar) == 1 }
        writeContact("Aunt")
        soon("the contact on the server") { count(book) == 1 }
        soon("the end of both syncs") { places.all().all { it.stopped == null } && connect.history().sumOf { it.sent.added } == 2 }
        assertEquals("0", one(Events.CONTENT_URI, Events.DIRTY, "${Events.CALENDAR_ID}=$calendarId"))
    }

    /** On a real phone Android once told the app about a change only after an hour. Here it never does. */
    @Test
    fun whatIWriteReachesTheServerEvenWhenAndroidDoesNotTell() {
        ready()
        val main = AccountManager.get(context).getAccountsByType("com.goreecloud.dav.connect").single()
        ContentResolver.setSyncAutomatically(main, CalendarContract.AUTHORITY, false)
        ContentResolver.setSyncAutomatically(bookAccount!!, ContactsContract.AUTHORITY, false)
        onlyWhatIsPlannedHere()
        Timing(context).rightAway = true
        Background.quiet = 1_000
        Background.watch(context)
        writeEvent("Dentist")
        soon("the event on the server", 300) { count(calendar) == 1 }
        // It goes on watching.
        writeContact("Aunt")
        soon("the contact on the server", 300) { count(book) == 1 }
        soon("nothing left to send") { Unsent(context).now() == 0 }
        val syncs = AtomicInteger()
        looking = { syncs.incrementAndGet() }
        writeEvent("Swimming")
        soon("the second event on the server", 300) { count(calendar) == 2 }
        // What the app itself writes does not wake it again and again.
        Thread.sleep(20_000)
        assertTrue("${syncs.get()} syncs for one event", syncs.get() in 1..2)
    }

    @Test
    fun theSameChangeIsTriedOnce() {
        ready()
        onlyWhatIsPlannedHere()
        val unsent = Unsent(context)
        assertEquals(0, unsent.now())
        assertFalse(unsent.isNew(0))
        writeEvent("Dentist")
        val first = unsent.now()
        assertTrue(unsent.isNew(first))
        unsent.tried(first)
        assertFalse(unsent.isNew(unsent.now()))
        resolver.update(Events.CONTENT_URI, contentValuesOf(Events.TITLE to "Dentist at ten"), "${Events.CALENDAR_ID}=$calendarId", null)
        assertTrue(unsent.isNew(unsent.now()))
        assertNull(runBlocking { connect.sync() })
        assertEquals(0, unsent.now())
        val aunt = writeContact("Aunt")
        val second = unsent.now()
        assertTrue(unsent.isNew(second))
        resolver.delete(ContentUris.withAppendedId(RawContacts.CONTENT_URI, aunt), null, null)
        assertTrue(unsent.now() != second)
    }

    @Test
    fun itWatchesOnlyWhenChangesAreSentRightAway() {
        val jobs = context.getSystemService(JobScheduler::class.java)
        ready()
        onlyWhatIsPlannedHere()
        Background.start(context)
        assertNull(jobs.getPendingJob(Background.WATCH))
        Timing(context).rightAway = true
        Background.start(context)
        assertEquals(2, jobs.getPendingJob(Background.WATCH)?.triggerContentUris?.size)
        Timing(context).rightAway = false
        Background.start(context)
        assertNull(jobs.getPendingJob(Background.WATCH))
    }

    /** Android stops a running job when the same one is planned again. */
    @Test
    fun aChangeDuringASyncDoesNotStopIt() {
        ready()
        val began = AtomicInteger()
        val ended = AtomicInteger()
        looking = {
            began.incrementAndGet()
            delay(4_000)
            ended.incrementAndGet()
        }
        Background.soon(context)
        soon("the first sync") { began.get() == 1 }
        Background.soon(context)
        soon("one more sync after it") { ended.get() == 2 }
        assertEquals(began.get(), ended.get())

        // One that was stopped in the middle does not hold up the next one.
        Background.soon(context)
        soon("a third sync") { began.get() == 3 }
        Background.stop(context)
        runBlocking { connect.rest() }
        Background.soon(context)
        soon("a sync after the stopped one") { ended.get() == 3 }
    }

    /** Android also asks for a sync on its own shortly after a calendar or address book was made. */
    private fun onlyWhatIsPlannedHere() {
        Timing(context).rightAway = false
        Background.stop(context)
        runBlocking { connect.rest() }
    }

    /** On a real phone the private network was up only after the first look, and the next one came more than an hour later. */
    @Test
    fun withoutAConnectionTheHourlySyncTriesAgainSoon() {
        val jobs = context.getSystemService(JobScheduler::class.java)
        ready()
        onlyWhatIsPlannedHere()
        Background.start(context)
        val without = AtomicInteger()
        looking = {
            without.incrementAndGet()
            throw IOException("made-up: no connection yet")
        }
        // Closing it before the answer is read would end the command too early.
        val answer = ParcelFileDescriptor.AutoCloseInputStream(InstrumentationRegistry.getInstrumentation().uiAutomation
            .executeShellCommand("cmd jobscheduler run -f ${context.packageName} ${Background.HOURLY}")).use { it.readBytes().decodeToString() }
        soon("the look without a connection, after \"${answer.trim()}\",", 60) { without.get() > 0 }
        soon("another try", 20) { jobs.getPendingJob(Background.SOON) != null }
        assertEquals(Background.MOMENT, jobs.getPendingJob(Background.SOON)?.minLatencyMillis)
        val with = AtomicInteger()
        looking = { with.incrementAndGet() }
        soon("the try that works", 300) { with.get() > 0 }
        // The try that worked may also have been the hourly one, when Android started it early. Then the other one still comes.
        soon("no more tries", 300) { jobs.getPendingJob(Background.SOON) == null }
    }

    @Test
    fun aRestartOfThePhoneLeadsToASync() {
        val jobs = context.getSystemService(JobScheduler::class.java)
        ready()
        onlyWhatIsPlannedHere()
        val restarted = Restarted()
        restarted.onReceive(context, Intent("com.example.SOMETHING_ELSE"))
        assertNull(jobs.getPendingJob(Background.SOON))
        restarted.onReceive(context, Intent(Intent.ACTION_BOOT_COMPLETED))
        assertEquals(Background.MOMENT, jobs.getPendingJob(Background.SOON)?.minLatencyMillis)
        val found = context.packageManager.queryBroadcastReceivers(Intent(Intent.ACTION_BOOT_COMPLETED).setPackage(context.packageName), 0)
        assertTrue(found.any { it.activityInfo.name == Restarted::class.java.name && !it.activityInfo.exported })
    }

    @Test
    fun theHourlySyncIsPlannedOnceAndEndsWithSigningOut() {
        val jobs = context.getSystemService(JobScheduler::class.java)
        ready("leaver")      // signing out withdraws the password, so no other test may use it
        Background.start(context)
        Background.start(context)
        val hourly = jobs.allPendingJobs.single { it.id == Background.HOURLY }
        assertTrue(hourly.isPeriodic && hourly.isPersisted && hourly.intervalMillis == 3_600_000L)
        val timing = Timing(context)
        try {
            timing.everyMinutes = 15
            Background.start(context)
            assertEquals(900_000L, jobs.getPendingJob(Background.HOURLY)?.intervalMillis)
            timing.everyMinutes = 0
            Background.start(context)
            assertNull(jobs.getPendingJob(Background.HOURLY))
        } finally {
            timing.everyMinutes = 60
        }
        Background.start(context)
        assertEquals(Left.DONE, runBlocking { connect.signOut(evenUnsent = true) })
        Background.soon(context)
        soon("the end of the hourly sync and of watching") { jobs.getPendingJob(Background.HOURLY) == null && jobs.getPendingJob(Background.WATCH) == null }
    }

    @Test
    fun turningOffTakesOnlyThatOneAway() {
        ready()
        val account = bookAccount
        assertEquals(calendar.name to book.name, one(Calendars.CONTENT_URI, Calendars.CALENDAR_DISPLAY_NAME, "${Calendars._ID}=$calendarId") to account?.name)
        writeEvent("Dentist")
        assertEquals(1, phone.unsent(calendar))
        assertEquals(Left.DONE, runBlocking { connect.turnOff(calendar.address) })
        assertEquals(null to account, calendarId to bookAccount)
        assertEquals(1, count(calendar))
        val aunt = writeContact("Aunt")
        assertEquals(1 to mapOf(book.address to 1), phone.unsent(book) to connect.counts())
        assertEquals(Left.DONE, runBlocking { connect.turnOff(book.address) })
        assertNull(bookAccount)
        assertEquals(1, count(book))
        soon("the end of the contact") { one(RawContacts.CONTENT_URI, RawContacts._ID, "${RawContacts._ID}=$aunt") == null }
    }

    @Test
    fun onlyReadingIsMarkedInAndroid() {
        there = listOf(calendar, book)
        ready()
        val aunt = writeContact("Aunt")
        assertNull(runBlocking { connect.sync() })
        there = listOf(calendar.copy(mayWrite = false), book.copy(mayWrite = false))
        assertNull(runBlocking { connect.sync() })
        assertEquals("${Calendars.CAL_ACCESS_READ}", one(Calendars.CONTENT_URI, Calendars.CALENDAR_ACCESS_LEVEL, "${Calendars._ID}=$calendarId"))
        // Android tells nobody about the mark, but it refuses the changes of other apps.
        fun readOnly() = resolver.update(Data.CONTENT_URI, contentValuesOf(StructuredName.FAMILY_NAME to "Made-up"),
            "${Data.RAW_CONTACT_ID}=$aunt AND ${Data.MIMETYPE}='${StructuredName.CONTENT_ITEM_TYPE}'", null) == 0
        assertTrue(readOnly())
        there = listOf(calendar, book)
        assertNull(runBlocking { connect.sync() })
        assertTrue(!readOnly())
        there = emptyList()
        assertNull(runBlocking { connect.sync() })
        assertTrue("it stays, only to read", readOnly())
        assertNotNull(calendarId)
    }

    @Test
    fun signingOutLeavesNothingAndTheServerForgetsThisPhone() {
        ready("spare")
        assertEquals(Left.DONE, runBlocking { connect.signOut() })
        val manager = AccountManager.get(context)
        assertEquals(0, manager.getAccountsByType("com.goreecloud.dav.connect").size + manager.getAccountsByType("com.goreecloud.dav.connect.book").size)
        assertNull(connect.login)
        soon("the end of the calendar", 30) { calendarId == null }
        runBlocking {
            connect.signedIn(login("spare"))
            connect.turnOnAll()
            assertEquals(Stopped.Why.SIGN_IN, connect.sync()?.why)
        }
    }

    private suspend fun Connect.turnOnAll() {
        places.found(there)
        there.forEach { turnOn(it.address) }
    }
}
