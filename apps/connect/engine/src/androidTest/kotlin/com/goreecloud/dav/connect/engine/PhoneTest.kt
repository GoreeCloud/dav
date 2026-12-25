// SPDX-License-Identifier: GPL-3.0-only
package com.goreecloud.dav.connect.engine

import android.Manifest
import android.accounts.Account
import android.accounts.AccountManager
import android.content.ContentResolver
import android.content.ContentUris
import android.content.ContentValues
import android.net.Uri
import android.provider.CalendarContract
import android.provider.CalendarContract.Events
import android.provider.CalendarContract.Reminders
import android.provider.ContactsContract
import android.provider.ContactsContract.CommonDataKinds.GroupMembership
import android.provider.ContactsContract.CommonDataKinds.Phone
import android.provider.ContactsContract.CommonDataKinds.StructuredName
import android.provider.ContactsContract.Data
import android.provider.ContactsContract.Groups
import android.provider.ContactsContract.RawContacts
import androidx.core.content.contentValuesOf
import androidx.test.platform.app.InstrumentationRegistry
import androidx.test.rule.GrantPermissionRule
import at.bitfire.davdroid.resource.local.LocalAddressBook
import at.bitfire.synctools.storage.LocalStorageClient
import at.bitfire.synctools.vcard.GroupMethod
import kotlinx.coroutines.runBlocking
import org.junit.After
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Rule
import org.junit.Test
import java.util.Base64

/**
 * Two phones in one: two accounts in the real calendar and contacts of Android. They sync over the real DAV server.
 * Events and contacts are written like another app would do it. Made-up data only.
 */
class PhoneTest {
    @get:Rule
    val allowed: GrantPermissionRule = GrantPermissionRule.grant(
        Manifest.permission.READ_CALENDAR, Manifest.permission.WRITE_CALENDAR, Manifest.permission.READ_CONTACTS, Manifest.permission.WRITE_CONTACTS)

    private val context = InstrumentationRegistry.getInstrumentation().context
    private val resolver: ContentResolver = context.contentResolver
    private val manager = AccountManager.get(context)
    private val open = mutableListOf<AutoCloseable>()

    @After
    fun close() = open.reversed().forEach { it.close() }

    private fun account(name: String) = Account(name, context.getString(com.goreecloud.dav.connect.engine.test.R.string.account_type)).also {
        manager.removeAccountExplicitly(it)
        assertTrue(manager.addAccountExplicitly(it, null, null))
        open += AutoCloseable { manager.removeAccountExplicitly(it) }
    }

    private fun client(authority: String) = LocalStorageClient(resolver.acquireContentProviderClient(authority)!!).also { open += it }

    private abstract inner class Synced(device: String, private val place: RemoteCollection, name: String = "Made-up $device") {
        val account = account(name)
        val trouble = Trouble()
        val remote = place.open(server.connect(device, trouble).also { open += it })
        val conflicts = StoredConflicts(context, null).also { open += it }
        abstract val items: Items<*>

        fun sync(): SyncReport = runBlocking { CollectionSync(place.address, remote, items, conflicts).run() }.also {
            it.stopped?.cause?.let { cause -> throw cause }
            assertEquals(emptyList<Problem>(), it.problems)
        }

        fun conflict() = runBlocking { conflicts.open() }.single()
        fun decide(choice: Choice) = runBlocking { conflicts.decide(conflict(), choice, remote) }
    }

    private fun rows(uri: Uri, where: String, vararg columns: String): List<List<String?>> =
        resolver.query(uri, columns, where, null, columns.first())!!.use { row ->
            buildList { while (row.moveToNext()) add(columns.indices.map { row.getString(it) }) }
        }

    // Calendar

    private inner class CalendarPhone(device: String, place: RemoteCollection) : Synced(device, place) {
        val calendar = calendarFor(account, client(CalendarContract.AUTHORITY), place)
        override val items = EventItems(calendar)
        val id = calendar.androidCalendar.id

        fun write(title: String, vararg more: Pair<String, Any?>): Long = ContentUris.parseId(resolver.insert(Events.CONTENT_URI, contentValuesOf(
            Events.CALENDAR_ID to id, Events.TITLE to title, Events.DTSTART to TEN, Events.DTEND to TEN + HOUR,
            Events.EVENT_TIMEZONE to "America/Chicago", *more).apply { if (containsKey(Events.DURATION)) remove(Events.DTEND) })!!)

        fun event(title: String) = events("${Events.TITLE}='$title'").single()[1]!!.toLong()
        fun events(where: String = "1") = rows(Events.CONTENT_URI, "${Events.CALENDAR_ID}=$id AND ${Events.DELETED}=0 AND $where", Events.TITLE, Events._ID)
        fun titles() = events("${Events.ORIGINAL_ID} IS NULL").map { it[0] }
        fun change(title: String, vararg values: Pair<String, Any?>) =
            assertEquals(1, resolver.update(ContentUris.withAppendedId(Events.CONTENT_URI, event(title)), contentValuesOf(*values), null, null))
        fun delete(title: String) = assertEquals(1, resolver.delete(ContentUris.withAppendedId(Events.CONTENT_URI, event(title)), null, null))
    }

    private fun calendars() = server.place(RemoteCollection.Kind.EVENTS).let { CalendarPhone("phone", it) to CalendarPhone("tablet", it) }

    @Test
    fun eventsGoBothWays() {
        val (a, b) = calendars()
        val id = a.write("Dentist", Events.EVENT_LOCATION to "Main Street 4", Events.DESCRIPTION to "Line one\nÉmilie; 😀, two")
        resolver.insert(Reminders.CONTENT_URI, contentValuesOf(
            Reminders.EVENT_ID to id, Reminders.MINUTES to 15, Reminders.METHOD to Reminders.METHOD_ALERT))
        a.write("Old")
        assertEquals(SyncReport(sent = Counts(added = 2)), a.sync())
        assertEquals(SyncReport(received = Counts(added = 2)), b.sync())
        assertEquals(SyncReport(), a.sync())
        val what = arrayOf(Events.TITLE, Events.DTSTART, Events.DTEND, Events.EVENT_TIMEZONE, Events.EVENT_LOCATION, Events.DESCRIPTION)
        assertEquals(
            rows(Events.CONTENT_URI, "${Events._ID}=$id", *what),
            rows(Events.CONTENT_URI, "${Events._ID}=${b.event("Dentist")}", *what))
        assertEquals(listOf(listOf("15")), rows(Reminders.CONTENT_URI, "${Reminders.EVENT_ID}=${b.event("Dentist")}", Reminders.MINUTES))

        b.change("Dentist", Events.TITLE to "Dentist moved", Events.DTSTART to TEN + HOUR, Events.DTEND to TEN + 2 * HOUR)
        b.delete("Old")
        assertEquals(SyncReport(sent = Counts(changed = 1, deleted = 1)), b.sync())
        assertEquals(SyncReport(received = Counts(changed = 1, deleted = 1)), a.sync())
        assertEquals(listOf("Dentist moved"), a.titles())
        assertEquals(SyncReport(), b.sync())
    }

    @Test
    fun oneOccurrenceOfARepeatedEventCanMove() {
        val (a, b) = calendars()
        a.write("Football", Events.RRULE to "FREQ=WEEKLY;COUNT=4", Events.DURATION to "PT1H")
        a.sync()
        b.sync()
        val week = 7 * 24 * HOUR
        fun CalendarPhone.exception(vararg values: Pair<String, Any?>) = resolver.insert(
            ContentUris.withAppendedId(Events.CONTENT_EXCEPTION_URI, event("Football")), contentValuesOf(*values))!!
        b.exception(Events.ORIGINAL_INSTANCE_TIME to TEN + week, Events.DTSTART to TEN + week + HOUR, Events.TITLE to "Football, later")
        b.exception(Events.ORIGINAL_INSTANCE_TIME to TEN + 2 * week, Events.STATUS to Events.STATUS_CANCELED)
        assertEquals(1, b.sync().sent.changed)
        assertEquals(1, a.sync().received.changed)
        for (phone in listOf(a, b)) {
            val times = CalendarContract.Instances.CONTENT_URI.buildUpon().appendPath("${TEN - HOUR}").appendPath("${TEN + 9 * week}").build()
            assertEquals(
                listOf(TEN to "Football", TEN + week + HOUR to "Football, later", TEN + 3 * week to "Football").map { listOf("${it.first}", it.second) },
                rows(times, "${Events.CALENDAR_ID}=${phone.id}", CalendarContract.Instances.BEGIN, CalendarContract.Instances.TITLE))
        }
        assertEquals(SyncReport(), b.sync())
    }

    @Test
    fun changesFromBeforeTheConnectionCameBackAllArrive() {
        val (a, b) = calendars()
        a.write("One")
        a.write("Two")
        a.sync()
        b.sync()
        a.trouble.before = { throw java.io.IOException("made-up: no connection") }
        a.change("One", Events.TITLE to "One, offline")
        a.write("Three, offline")
        assertEquals(Stopped.Why.OFFLINE, runCatching { a.sync() }.exceptionOrNull()?.let { Stopped.because(it).why })
        b.delete("Two")
        b.sync()
        a.trouble.none()
        a.sync()
        b.sync()
        assertEquals(listOf("One, offline", "Three, offline").let { it to it }, a.titles() to b.titles())
    }

    private fun changedTwice(): Pair<CalendarPhone, CalendarPhone> {
        val (a, b) = calendars()
        a.write("Dentist")
        a.sync()
        b.sync()
        a.change("Dentist", Events.TITLE to "Dentist at ten")
        b.change("Dentist", Events.TITLE to "Dentist at eleven")
        a.sync()
        assertEquals(1, b.sync().conflicts)
        assertEquals(listOf("Dentist at ten"), b.titles())
        assertEquals(SyncReport(), b.sync())
        return a to b
    }

    @Test
    fun twoChangesToOneEventAreNoticed() {
        val (a, b) = changedTwice()
        assertEquals(Outcome.DONE, b.decide(Choice.MINE))
        b.sync()
        a.sync()
        assertEquals(listOf("Dentist at eleven").let { it to it }, a.titles() to b.titles())
    }

    @Test
    fun bothVersionsCanStayAsTwoEvents() {
        val (a, b) = changedTwice()
        assertEquals(Outcome.DONE, b.decide(Choice.BOTH))
        b.sync()
        a.sync()
        assertEquals(listOf("Dentist at eleven", "Dentist at ten").let { it to it }, a.titles() to b.titles())
    }

    @Test
    fun aLostAnswerMakesNoSecondEvent() {
        val (a, b) = calendars()
        a.write("Dentist", Events.RRULE to "FREQ=WEEKLY;COUNT=4", Events.DURATION to "PT1H", Events.DESCRIPTION to "A long text; with, marks. ".repeat(9))
        a.trouble.loseAnswerTo("PUT")
        runCatching { a.sync() }
        a.trouble.none()
        assertEquals(0, a.sync().conflicts)
        a.change("Dentist", Events.EVENT_LOCATION to "Main Street 4")
        a.trouble.loseAnswerTo("PUT")
        runCatching { a.sync() }
        a.trouble.none()
        assertEquals(0, a.sync().conflicts)
        b.sync()
        assertEquals(listOf("Dentist"), b.titles())
    }

    @Test
    fun aChangeDuringItsUploadIsNotLost() {
        val (a, b) = calendars()
        a.write("First try")
        a.trouble.once("PUT") { a.change("First try", Events.TITLE to "Second try") }
        a.sync()
        a.sync()
        b.sync()
        assertEquals(listOf("Second try").let { it to it }, a.titles() to b.titles())
    }

    @Test
    fun aCalendarIsMadeOnceAndFollowsTheServer() {
        val place = server.place(RemoteCollection.Kind.EVENTS)
        val account = account("Made-up phone")
        val client = client(CalendarContract.AUTHORITY)
        val first = calendarFor(account, client, place)
        val again = calendarFor(account, client, place.copy(name = "New name", mayWrite = false))
        assertEquals(first.androidCalendar.id, again.androidCalendar.id)
        assertEquals("New name", again.androidCalendar.displayName)
        assertTrue(again.readOnly && !first.readOnly)
    }

    // Contacts

    private inner class ContactPhone(device: String, place: RemoteCollection, name: String = "Made-up $device") : Synced(device, place, name) {
        override val items = ContactItems(LocalAddressBook(context, account, client(ContactsContract.AUTHORITY), GroupMethod.GROUP_VCARDS))
        private val mine = "${RawContacts.ACCOUNT_NAME}='${account.name}' AND ${RawContacts.ACCOUNT_TYPE}='${account.type}' AND ${RawContacts.DELETED}=0"
        private fun ofMine() = contentValuesOf(RawContacts.ACCOUNT_NAME to account.name, RawContacts.ACCOUNT_TYPE to account.type)

        fun write(name: String, number: String): Long {
            val id = ContentUris.parseId(resolver.insert(RawContacts.CONTENT_URI, ofMine())!!)
            data(id, StructuredName.CONTENT_ITEM_TYPE, StructuredName.GIVEN_NAME to name)
            data(id, Phone.CONTENT_ITEM_TYPE, Phone.NUMBER to number, Phone.TYPE to Phone.TYPE_MOBILE)
            return id
        }

        fun data(contact: Long, type: String, vararg values: Pair<String, Any?>) =
            resolver.insert(Data.CONTENT_URI, contentValuesOf(Data.RAW_CONTACT_ID to contact, Data.MIMETYPE to type, *values))!!

        private fun data(contact: Long, type: String, column: String) =
            rows(Data.CONTENT_URI, "${Data.RAW_CONTACT_ID}=$contact AND ${Data.MIMETYPE}='$type'", column).map { it[0] }

        fun contacts() = rows(RawContacts.CONTENT_URI, mine, RawContacts._ID).map { it[0]!!.toLong() }
        fun contact(name: String) = contacts().single { data(it, StructuredName.CONTENT_ITEM_TYPE, StructuredName.GIVEN_NAME) == listOf(name) }
        fun people() = contacts().associate {
            data(it, StructuredName.CONTENT_ITEM_TYPE, StructuredName.GIVEN_NAME).single() to data(it, Phone.CONTENT_ITEM_TYPE, Phone.NUMBER).single()
        }

        fun number(name: String, number: String) = assertEquals(1, resolver.update(Data.CONTENT_URI, contentValuesOf(Phone.NUMBER to number),
            "${Data.RAW_CONTACT_ID}=${contact(name)} AND ${Data.MIMETYPE}='${Phone.CONTENT_ITEM_TYPE}'", null))
        fun delete(name: String) = assertEquals(1, resolver.delete(ContentUris.withAppendedId(RawContacts.CONTENT_URI, contact(name)), null, null))

        fun group(title: String): Long = ContentUris.parseId(resolver.insert(Groups.CONTENT_URI, ofMine().apply { put(Groups.TITLE, title) })!!)
        fun groups(): Map<String?, List<String?>> = rows(Groups.CONTENT_URI, mine, Groups.TITLE, Groups._ID).associate { (title, id) ->
            title to contacts().filter { id in data(it, GroupMembership.CONTENT_ITEM_TYPE, GroupMembership.GROUP_ROW_ID) }
                .map { data(it, StructuredName.CONTENT_ITEM_TYPE, StructuredName.GIVEN_NAME).single() }.sortedBy { it }
        }
    }

    private fun books() = server.place(RemoteCollection.Kind.CONTACTS).let { ContactPhone("phone", it) to ContactPhone("tablet", it) }

    @Test
    fun contactsGoBothWays() {
        val (a, b) = books()
        a.write("Émilie", "555-0101")
        a.write("Uncle", "555-0102")
        assertEquals(SyncReport(sent = Counts(added = 2)), a.sync())
        assertEquals(SyncReport(received = Counts(added = 2)), b.sync())
        assertEquals(mapOf("Émilie" to "555-0101", "Uncle" to "555-0102"), b.people())
        assertEquals(SyncReport(), a.sync())

        b.number("Émilie", "555-0199")
        b.delete("Uncle")
        assertEquals(SyncReport(sent = Counts(changed = 1, deleted = 1)), b.sync())
        assertEquals(SyncReport(received = Counts(changed = 1, deleted = 1)), a.sync())
        assertEquals(mapOf("Émilie" to "555-0199"), a.people())
    }

    @Test
    fun twoChangesToOneContactAreNoticed() {
        val (a, b) = books()
        a.write("Uncle", "555-0101")
        a.sync()
        b.sync()
        a.number("Uncle", "555-0110")
        b.number("Uncle", "555-0111")
        a.sync()
        assertEquals(1, b.sync().conflicts)
        assertEquals(mapOf("Uncle" to "555-0110"), b.people())
        assertEquals(Outcome.DONE, b.decide(Choice.MINE))
        b.sync()
        a.sync()
        assertEquals(mapOf("Uncle" to "555-0111").let { it to it }, a.people() to b.people())
    }

    @Test
    fun aLostAnswerMakesNoSecondContact() {
        val (a, b) = books()
        a.write("Uncle", "555-0101")
        for (number in listOf("555-0102", "555-0103")) {
            a.trouble.loseAnswerTo("PUT")
            runCatching { a.sync() }
            a.trouble.none()
            assertEquals(0, a.sync().conflicts)
            a.number("Uncle", number)
        }
        a.sync()
        b.sync()
        assertEquals(mapOf("Uncle" to "555-0103"), b.people())
    }

    @Test
    fun groupsKeepTheirMembers() {
        val (a, b) = books()
        val family = a.group("Family")
        for (name in listOf("Aunt", "Uncle"))
            a.data(a.write(name, "555-0101"), GroupMembership.CONTENT_ITEM_TYPE, GroupMembership.GROUP_ROW_ID to family)
        a.write("Dentist", "555-0102")
        assertEquals(SyncReport(sent = Counts(added = 4)), a.sync())
        assertEquals(SyncReport(received = Counts(added = 4)), b.sync())
        assertEquals(SyncReport(), a.sync())
        assertEquals(mapOf("Family" to listOf("Aunt", "Uncle")), b.groups())
        assertEquals(3, b.people().size)

        val there = rows(Groups.CONTENT_URI, "${Groups.ACCOUNT_NAME}='${b.account.name}'", Groups._ID).single().single()
        b.data(b.contact("Dentist"), GroupMembership.CONTENT_ITEM_TYPE, GroupMembership.GROUP_ROW_ID to there)
        assertEquals(SyncReport(sent = Counts(changed = 2)), b.sync())
        assertEquals(SyncReport(received = Counts(changed = 2)), a.sync())
        assertEquals(mapOf("Family" to listOf("Aunt", "Dentist", "Uncle")), a.groups())
        assertEquals(SyncReport(), b.sync())
    }

    @Test
    fun contactsOfOtherAccountsStayUntouched() {
        val (a, b) = books()
        val other = ContactPhone("tablet", server.place(RemoteCollection.Kind.CONTACTS), "Another app")
        val group = other.group("Their group")
        other.data(other.write("Not mine", "555-0150"), GroupMembership.CONTENT_ITEM_TYPE, GroupMembership.GROUP_ROW_ID to group)
        // Contacts that are only on this phone have no account.
        val local = ContentUris.parseId(resolver.insert(RawContacts.CONTENT_URI, ContentValues())!!)
        try {
            val not = arrayOf(a, b).joinToString(" AND ") { "ifnull(${RawContacts.ACCOUNT_NAME},'')!='${it.account.name}'" }
            fun everythingElse() = listOf(
                rows(RawContacts.CONTENT_URI, not, RawContacts._ID, RawContacts.VERSION, RawContacts.DIRTY, RawContacts.DELETED),
                rows(Groups.CONTENT_URI, not, Groups._ID, Groups.VERSION, Groups.DIRTY, Groups.DELETED))
            val before = everythingElse()
            assertTrue(before.all { it.isNotEmpty() })
            a.write("Aunt", "555-0101")
            a.sync()
            b.sync()
            b.delete("Aunt")
            b.sync()
            a.sync()
            assertEquals(before, everythingElse())
        } finally {
            resolver.delete(ContentUris.withAppendedId(RawContacts.CONTENT_URI, local), null, null)
        }
    }

    @Test
    fun zzPrint() {
        val (a, _) = books()
        fun all(what: String) {
            println(what)
            for (uri in listOf(RawContacts.CONTENT_URI, Groups.CONTENT_URI))
                resolver.query(uri, null, null, null, null)!!.use { row ->
                    while (row.moveToNext())
                        android.util.Log.e("TestRunner", "$what $uri " + row.columnNames.mapIndexedNotNull { i, n -> runCatching { row.getString(i) }.getOrNull()?.let { "$n=$it" } })
                }
        }
        all("empty")
        a.write("Aunt", "555-0101")
        all("written")
        android.util.Log.e("TestRunner", a.sync().toString())
        all("synced")
        error("only prints")
    }

    companion object {
        const val HOUR = 3_600_000L
        const val TEN = 1_800_028_800_000L    // January 15, 2027, 10 in the morning in Chicago

        val server by lazy {
            TestServer(String(Base64.getUrlDecoder().decode(InstrumentationRegistry.getArguments().getString("dav")!!)))
        }
    }
}
