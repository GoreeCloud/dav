// SPDX-License-Identifier: GPL-3.0-only
package com.goreecloud.dav.connect.engine

import android.content.Context
import at.bitfire.dav4jvm.ktor.DavCalendar
import at.bitfire.davdroid.resource.local.LocalCollection
import at.bitfire.davdroid.resource.local.LocalResource
import at.bitfire.davdroid.resource.local.SyncState
import at.bitfire.davdroid.resource.remote.CollectionSyncItem
import at.bitfire.davdroid.resource.remote.WebDavCollection
import at.bitfire.davdroid.resource.remote.WebDavCollection.Capabilities
import at.bitfire.davdroid.resource.remote.WebDavCollection.MultiGetItem
import com.goreecloud.dav.connect.engine.Conflict.Kind
import io.ktor.client.HttpClient
import io.ktor.client.request.get
import io.ktor.http.Url
import io.ktor.http.content.TextContent
import kotlinx.coroutines.flow.asFlow
import kotlinx.coroutines.flow.flow
import kotlinx.coroutines.flow.toList
import kotlinx.coroutines.runBlocking
import org.junit.After
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertThrows
import org.junit.Assert.assertTrue
import org.junit.Test
import org.junit.runner.RunWith
import org.robolectric.RobolectricTestRunner
import org.robolectric.RuntimeEnvironment
import java.io.IOException
import java.time.Duration
import java.time.Instant
import java.util.Optional

/** Syncs phones that only exist in memory with the real DAV server. Made-up data only. */
@RunWith(RobolectricTestRunner::class)
class SyncTest {
    private val place = server.place(RemoteCollection.Kind.EVENTS)
    private val phones = mutableListOf<Phone>()
    private val a = Phone("phone")
    private val b = Phone("tablet")

    inner class Phone(device: String, readOnly: Boolean = false) {
        val trouble = Trouble()
        private val http = server.connect(device, trouble)
        val remote = place.open(http)
        val calendar = Memory(readOnly)
        val conflicts = StoredConflicts(RuntimeEnvironment.getApplication(), null)

        init { phones += this }

        fun sync(from: WebDavCollection = remote): SyncReport = runBlocking { CollectionSync(place.address, from, calendar, conflicts).run() }

        /** A sync that must get through. */
        fun synced(): SyncReport = sync().also {
            assertNull(it.stopped)
            assertEquals(emptyList<Problem>(), it.problems)
        }

        fun conflict() = runBlocking { conflicts.open() }.single()
        fun decide(choice: Choice) = runBlocking { conflicts.decide(conflict(), choice, remote) }
        fun titles() = calendar.items.filter { !it.deleted }.map { it.title }.sorted()

        fun close() {
            http.close()
            conflicts.close()
        }
    }

    @After
    fun close() = phones.forEach { it.close() }

    private fun together(vararg titles: String) {
        titles.forEach { a.calendar.write(it) }
        a.synced()
        b.synced()
        assertEquals(titles.sorted(), b.titles())
    }

    @Test
    fun `a new, a changed and a deleted event reach the other phone`() {
        a.calendar.write("Dentist")
        a.calendar.write("Football")
        a.calendar.write("Old")
        assertEquals(SyncReport(sent = Counts(added = 3)), a.sync())
        assertEquals(SyncReport(received = Counts(added = 3)), b.sync())
        assertEquals(SyncReport(), a.sync())

        a.calendar["Dentist"].change("Dentist moved")
        a.calendar["Old"].delete()
        assertEquals(SyncReport(sent = Counts(changed = 1, deleted = 1)), a.sync())
        b.calendar.write("From the tablet")
        assertEquals(SyncReport(sent = Counts(added = 1), received = Counts(changed = 1, deleted = 1)), b.sync())
        assertEquals(SyncReport(received = Counts(added = 1)), a.sync())
        val now = listOf("Dentist moved", "Football", "From the tablet")
        assertEquals(now to now, a.titles() to b.titles())
    }

    @Test
    fun `changes made offline on both phones arrive later`() {
        together("One", "Two")
        a.trouble.before = { throw IOException("made-up: no connection") }
        a.calendar["One"].change("One changed offline")
        a.calendar.write("Three made offline")
        repeat(2) { assertEquals(Stopped.Why.OFFLINE, a.sync().stopped?.why) }
        b.calendar["Two"].delete()
        b.calendar.write("Four")
        b.synced()
        a.trouble.none()
        a.synced()
        b.synced()
        val now = listOf("Four", "One changed offline", "Three made offline")
        assertEquals(now to now, a.titles() to b.titles())
    }

    private fun changedTwice() {
        together("Dentist")
        a.calendar["Dentist"].change("Dentist at ten")
        b.calendar["Dentist"].change("Dentist at eleven")
        a.synced()
        assertEquals(1, b.synced().conflicts)
        assertEquals(listOf("Dentist at ten"), b.titles())
        val conflict = b.conflict()
        assertEquals(Kind.CHANGED_TWICE, conflict.kind)
        assertTrue("SUMMARY:Dentist at eleven" in conflict.mine!! && "SUMMARY:Dentist at ten" in conflict.theirs!!)
        assertEquals(SyncReport(), b.sync())
    }

    private fun everywhere(vararg titles: String) {
        b.synced()
        a.synced()
        assertEquals(titles.sorted() to titles.sorted(), a.titles() to b.titles())
        assertEquals(emptyList<Conflict>(), runBlocking { b.conflicts.open() })
    }

    @Test
    fun `two changes to one event are noticed, and mine wins if I say so`() {
        changedTwice()
        assertEquals(Outcome.DONE, b.decide(Choice.MINE))
        everywhere("Dentist at eleven")
    }

    @Test
    fun `two changes to one event are noticed, and the other one stays if I say so`() {
        changedTwice()
        assertEquals(Outcome.DONE, b.decide(Choice.THEIRS))
        everywhere("Dentist at ten")
    }

    @Test
    fun `two changes to one event are noticed, and both stay if I say so`() {
        changedTwice()
        assertEquals(Outcome.DONE, b.decide(Choice.BOTH))
        everywhere("Dentist at eleven", "Dentist at ten")
        assertEquals(2, a.calendar.items.map { it.uid }.distinct().size)
    }

    @Test
    fun `keeping both does not make a third event when the answer gets lost`() {
        changedTwice()
        b.trouble.loseAnswerTo("PUT")
        assertThrows(IOException::class.java) { b.decide(Choice.BOTH) }
        b.trouble.none()
        assertEquals(Outcome.DONE, b.decide(Choice.BOTH))
        everywhere("Dentist at eleven", "Dentist at ten")
    }

    @Test
    fun `my decision does not overwrite a version that I have not seen`() {
        changedTwice()
        a.calendar["Dentist at ten"].change("Dentist at nine")
        a.synced()
        assertEquals(Outcome.CHANGED_AGAIN, b.decide(Choice.MINE))
        assertTrue("SUMMARY:Dentist at nine" in b.conflict().theirs!!)
        assertEquals(Outcome.DONE, b.decide(Choice.MINE))
        everywhere("Dentist at eleven")
    }

    @Test
    fun `my decision counts when only its answer got lost`() {
        changedTwice()
        b.trouble.loseAnswerTo("PUT")
        assertThrows(IOException::class.java) { b.decide(Choice.MINE) }
        b.trouble.none()
        assertEquals(Outcome.DONE, b.decide(Choice.MINE))
        everywhere("Dentist at eleven")
    }

    private fun deletedHere() {
        together("Dentist")
        a.calendar["Dentist"].change("Dentist at ten")
        b.calendar["Dentist"].delete()
        a.synced()
        assertEquals(1, b.synced().conflicts)
        assertEquals(Kind.DELETED_HERE, b.conflict().kind)
        assertEquals(listOf("Dentist at ten"), b.titles())
    }

    @Test
    fun `deleted here but changed there comes back until I decide`() {
        deletedHere()
        assertEquals(Outcome.DONE, b.decide(Choice.MINE))
        everywhere()
    }

    @Test
    fun `deleted here but changed there can stay`() {
        deletedHere()
        assertEquals(Outcome.DONE, b.decide(Choice.THEIRS))
        everywhere("Dentist at ten")
    }

    private fun deletedThere() {
        together("Dentist")
        a.calendar["Dentist"].delete()
        b.calendar["Dentist"].change("Dentist at eleven")
        a.synced()
        assertEquals(1, b.synced().conflicts)
        assertEquals(Kind.DELETED_THERE, b.conflict().kind)
        assertEquals(emptyList<String>(), b.titles())
    }

    @Test
    fun `changed here but deleted there is kept until I decide`() {
        deletedThere()
        assertEquals(Outcome.DONE, b.decide(Choice.MINE))
        everywhere("Dentist at eleven")
    }

    @Test
    fun `changed here but deleted there can stay deleted`() {
        deletedThere()
        assertEquals(Outcome.DONE, b.decide(Choice.THEIRS))
        everywhere()
    }

    @Test
    fun `my deletion counts when only its answer got lost`() {
        deletedHere()
        b.trouble.loseAnswerTo("DELETE")
        assertThrows(IOException::class.java) { b.decide(Choice.MINE) }
        b.trouble.none()
        assertEquals(Outcome.DONE, b.decide(Choice.MINE))
        everywhere()
    }

    @Test
    fun `without a known version nothing is overwritten or deleted`() {
        together("One", "Two")
        for (title in listOf("One", "Two"))
            a.calendar[title].change("$title from the phone")
        a.synced()
        b.calendar.items.forEach { it.eTag = null }
        b.calendar["One"].change("One from the tablet")
        b.calendar["Two"].delete()
        assertEquals(2, b.synced().conflicts)
        assertEquals(listOf("One from the phone", "Two from the phone"), b.titles())
        assertEquals(setOf(Kind.CHANGED_TWICE, Kind.DELETED_HERE), runBlocking { b.conflicts.open() }.map { it.kind }.toSet())
        assertEquals(SyncReport(), a.sync())
    }

    @Test
    fun `a conflict waits until I stop writing`() {
        together("Dentist")
        a.calendar["Dentist"].change("Dentist at ten")
        a.synced()
        b.calendar["Dentist"].change("Dentist at ele")
        b.trouble.once("REPORT") { b.calendar["Dentist at ele"].change("Dentist at eleven") }
        assertEquals(0, b.synced().conflicts)
        assertEquals(listOf("Dentist at eleven"), b.titles())
        assertEquals(1, b.synced().conflicts)
        assertTrue("SUMMARY:Dentist at eleven" in b.conflict().mine!!)
    }

    @Test
    fun `there is nothing to decide where I may only read`() {
        together("Dentist")
        val reader = Phone("watch", readOnly = true)
        reader.synced()
        reader.calendar.write("New here")
        reader.synced()
        for (choice in listOf(Choice.MINE, Choice.BOTH))
            assertThrows(IllegalArgumentException::class.java) { reader.decide(choice) }
        assertEquals(Outcome.DONE, reader.decide(Choice.THEIRS))
    }

    @Test
    fun `a sync without news asks only once`() {
        together("Dentist")
        var questions = 0
        a.trouble.before = { questions++ }
        assertEquals(SyncReport(), a.sync())
        assertEquals(1, questions)
    }

    /** Lists the changes in parts, as a server may do. [stuck] never comes to an end. */
    private inner class InParts(private val whole: WebDavCollection, private val stuck: Boolean = false) : WebDavCollection by whole {
        private var all = emptyList<CollectionSyncItem>()
        private fun state(value: String) = CollectionSyncItem.SyncToken(at.bitfire.dav4jvm.property.webdav.SyncToken(value))
        override fun listChanges(since: SyncState?) = flow {
            val part = since?.value?.substringAfter("part ", "")?.toIntOrNull() ?: 0
            if (part == 0)
                all = whole.listChanges(since).toList()
            val changes = all.filter { it !is CollectionSyncItem.SyncToken }
            changes.drop(part * 2).take(2).forEach { emit(it) }
            if (stuck || changes.size > part * 2 + 2) {
                emit(CollectionSyncItem.FurtherChanges)
                emit(state(if (stuck) "part 1" else "part ${part + 1}"))
            } else
                emit(all.single { it is CollectionSyncItem.SyncToken })
        }
    }

    @Test
    fun `a long list may come in parts and break off between them`() {
        together("1", "2", "3", "4", "5", "Gone")
        a.calendar["Gone"].delete()
        a.calendar.write("6")
        a.synced()
        b.calendar.lastSyncState = null
        var reports = 0
        b.trouble.before = { if (it.method.value == "REPORT" && ++reports == 3) throw IOException("made-up trouble") }
        val parts = InParts(b.remote)
        b.calendar.items.forEach { it.eTag = "old" }
        b.calendar.forgotten()
        assertEquals(Stopped.Why.OFFLINE, b.sync(parts).stopped?.why)
        assertEquals("the first part is done", true, b.calendar.lastSyncState?.initialSync)
        b.trouble.none()
        assertNull(b.sync(parts).stopped)
        assertEquals(listOf("1", "2", "3", "4", "5", "6"), b.titles())
        assertEquals(SyncReport(), b.sync())
    }

    @Test(timeout = 60_000)
    fun `a list that never ends is given up`() {
        together("1", "2", "3")
        b.calendar.lastSyncState = null
        assertEquals(Stopped.Why.SERVER, b.sync(InParts(b.remote, stuck = true)).stopped?.why)
    }

    @Test
    fun `deleted on both phones is no conflict`() {
        together("Dentist")
        a.calendar["Dentist"].delete()
        b.calendar["Dentist"].delete()
        a.synced()
        assertEquals(0, b.synced().conflicts)
        everywhere()
    }

    @Test
    fun `a lost answer makes no second event and no conflict`() {
        a.calendar.write("New")
        a.trouble.loseAnswerTo("PUT")
        assertEquals(Stopped.Why.OFFLINE, a.sync().stopped?.why)
        a.trouble.none()
        assertEquals(0, a.synced().conflicts)
        b.synced()
        assertEquals(listOf("New"), b.titles())

        a.calendar["New"].change("Changed")
        a.trouble.loseAnswerTo("PUT")
        a.sync()
        a.trouble.none()
        assertEquals(0, a.synced().conflicts)
        assertEquals(SyncReport(), a.sync())
        b.synced()
        assertEquals(listOf("Changed"), b.titles())

        a.calendar["Changed"].delete()
        a.trouble.loseAnswerTo("DELETE")
        a.sync()
        a.trouble.none()
        assertEquals(0, a.synced().conflicts)
        b.synced()
        assertEquals(emptyList<String>() to emptyList<String>(), a.titles() to b.titles())
    }

    @Test
    fun `a change during its own upload is sent by the next sync`() {
        together("Dentist")
        a.calendar["Dentist"].change("First try")
        a.trouble.once("PUT") { a.calendar["First try"].change("Second try") }
        a.synced()
        assertEquals(listOf("Second try"), a.titles())
        assertEquals(0, a.synced().conflicts)
        b.synced()
        assertEquals(listOf("Second try"), b.titles())
    }

    @Test
    fun `a new event that changes during its upload is one event`() {
        a.calendar.write("First try")
        a.trouble.once("PUT") { a.calendar["First try"].change("Second try") }
        a.synced()
        a.synced()
        b.synced()
        assertEquals(listOf("Second try") to listOf("Second try"), a.titles() to b.titles())
    }

    @Test
    fun `a change during a download is not overwritten`() {
        together("Dentist")
        b.calendar["Dentist"].change("From the tablet")
        b.synced()
        a.trouble.once("REPORT") { a.calendar["Dentist"].change("Just now") }
        assertEquals(0, a.synced().conflicts)
        assertEquals(listOf("Just now"), a.titles())
        assertEquals(1, a.synced().conflicts)
        assertTrue("Just now" in a.conflict().mine!!)
        assertEquals(listOf("From the tablet"), a.titles())
    }

    @Test
    fun `a change during a sync is not lost when the event is deleted there`() {
        together("Dentist")
        b.calendar["Dentist"].delete()
        b.synced()
        a.trouble.once("REPORT") { a.calendar["Dentist"].change("Just now") }
        a.synced()
        assertEquals(1, a.synced().conflicts)
        assertEquals(Kind.DELETED_THERE, a.conflict().kind)
    }

    @Test
    fun `someone who may only read gets everything, and their own words are kept`() {
        together("Dentist", "Football")
        val reader = Phone("watch", readOnly = true)
        assertEquals(SyncReport(received = Counts(added = 2)), reader.sync())
        reader.calendar["Dentist"].change("Not allowed")
        reader.calendar["Football"].delete()
        reader.calendar.write("New here")
        assertEquals(2, reader.synced().conflicts)
        assertEquals(listOf("Dentist", "Football"), reader.titles())
        val kept = runBlocking { reader.conflicts.open() }
        assertEquals(setOf(Kind.NOT_ALLOWED), kept.map { it.kind }.toSet())
        assertTrue(kept.any { "Not allowed" in it.mine!! } && kept.any { "New here" in it.mine!! })
        assertEquals(SyncReport(), a.sync())
    }

    @Test
    fun `a change that the server refuses is reported and tried again`() {
        together("Dentist")
        val reader = Phone("watch")     // it thinks that it may write
        reader.synced()
        reader.calendar["Dentist"].change("Not allowed")
        reader.calendar.write("New here")
        repeat(2) {
            val report = reader.sync()
            assertEquals(listOf(403, 403), report.problems.map { it.answer })
            assertNull(report.stopped)
        }
        assertEquals(listOf("New here", "Not allowed"), reader.titles())
    }

    @Test
    fun `a wrong password stops the sync and changes nothing`() {
        a.calendar.write("Dentist")
        val http = connect(server.url, "anna", "wrong")
        val report = runBlocking { CollectionSync(place.address, place.open(http), a.calendar, a.conflicts).run() }
        http.close()
        assertEquals(Stopped.Why.SIGN_IN, report.stopped?.why)
        a.synced()
        b.synced()
        assertEquals(listOf("Dentist"), b.titles())
    }

    @Test
    fun `when the server forgot what I saw, everything is compared`() {
        together("Gone", "Stays")
        b.calendar["Gone"].delete()
        b.calendar.write("New")
        b.synced()
        a.calendar.lastSyncState = SyncState(SyncState.Type.SYNC_TOKEN, "http://radicale.org/ns/sync/" + "0".repeat(64))
        a.calendar.forgotten()
        assertEquals(SyncReport(received = Counts(added = 1, deleted = 2)), a.sync())
        assertEquals(listOf("New", "Stays"), a.titles())
    }

    @Test
    fun `an event that this phone cannot read does not hold up the others`() {
        a.calendar.write("BROKEN")
        a.calendar.write("Fine")
        a.synced()
        val report = b.sync()
        assertNull(report.stopped)
        assertEquals(listOf(null), report.problems.map { it.answer })
        assertEquals(listOf("Fine"), b.titles())
    }

    @Test
    fun `a first sync that breaks off goes on later`() {
        val all = (10..64).map { "Event $it" }
        all.forEach { a.calendar.write(it) }
        a.synced()
        var reports = 0
        b.trouble.before = { if (it.method.value == "REPORT" && ++reports == 3) throw IOException("made-up trouble") }
        assertEquals(Stopped.Why.OFFLINE, b.sync().stopped?.why)
        assertEquals(20, b.titles().size)
        b.trouble.none()
        b.synced()
        assertEquals(all, b.titles())
    }

    @Test
    fun `the server says what there is`() = runBlocking {
        val http = server.connect("phone")
        val found = discover(http, server.url)
        assertEquals(RemoteCollection.Kind.entries.toSet(), found.map { it.kind }.toSet())
        assertTrue(found.all { it.mayWrite && it.address.host == server.url.host })
        assertEquals("Calendar 3", found.single { it.address.encodedPath == "/anna/c3/" }.name)
        http.close()
        val watch = server.connect("watch")
        assertTrue(discover(watch, server.url).let { all -> all.size == found.size && all.none { it.mayWrite } })
        watch.close()
    }

    @Test
    fun `a calendar of somebody else is found and works both ways`() = runBlocking {
        val http = server.connect("dora", user = "dora")
        val found = discover(http, server.url)
        assertEquals(mapOf("/dora/anna~club/" to true, "/dora/anna~plan/" to false), found.associate { it.address.encodedPath to it.mayWrite })
        assertEquals(setOf("Anna López"), found.map { it.by }.toSet())
        assertEquals(setOf("Club", "Plan"), found.map { it.name }.toSet())

        suspend fun sync(there: RemoteCollection, from: HttpClient, calendar: Memory, conflicts: Conflicts) =
            CollectionSync(there.address, there.open(from), calendar, conflicts).run().also { assertNull(it.stopped); assertEquals(emptyList<Problem>(), it.problems) }
        val hers = found.single { it.name == "Club" }
        val own = server.connect("phone")
        val annas = discover(own, server.url).single { it.name == "Club" }
        assertEquals("/anna/club/", annas.address.encodedPath)
        assertEquals(null to true, annas.by to annas.othersWrite)
        assertFalse("nobody but Dora may do more than look", discover(own, server.url).single { it.name == "Plan" }.othersWrite)
        val dora = Memory(false)
        val anna = Memory(false)
        StoredConflicts(RuntimeEnvironment.getApplication(), null).use { conflicts ->
            dora.write("Match")
            assertEquals(Counts(added = 1), sync(hers, http, dora, conflicts).sent)
            assertEquals(Counts(added = 1), sync(annas, own, anna, conflicts).received)
            anna["Match"].change("Match moved")
            sync(annas, own, anna, conflicts)
            assertEquals(Counts(changed = 1), sync(hers, http, dora, conflicts).received)
            dora["Match moved"].delete()
            assertEquals(Counts(deleted = 1), sync(hers, http, dora, conflicts).sent)
            assertEquals(Counts(deleted = 1), sync(annas, own, anna, conflicts).received)

            dora.write("Final")
            sync(hers, http, dora, conflicts)
            val file = dora["Final"].fileName!!
            val told = lastChange(own, server.url, annas.address, file, "phone")!!
            assertEquals(Someone("Dora"), told.copy(at = null))
            assertTrue(Duration.between(told.at, Instant.now()).abs() < Duration.ofMinutes(5))
            assertEquals("on this phone", null, lastChange(http, server.url, hers.address, file, "phone"))
            assertEquals(Someone("Dora", "phone"), lastChange(http, server.url, hers.address, file, "tablet")?.copy(at = null))
            assertEquals(null, lastChange(own, server.url, annas.address, "no such one.ics", "phone"))
            dora["Final"].delete()
            sync(hers, http, dora, conflicts)
            assertEquals("also a deletion", Someone("Dora"), lastChange(own, server.url, annas.address, file, "phone")?.copy(at = null))
        }
        http.close()
        own.close()
    }

    @Test
    fun `the password goes only to its own server and only over HTTPS`() = runBlocking {
        assertThrows(IllegalArgumentException::class.java) { connect(Url("http://dav.example/"), "anna", "secret") }
        val sent = mutableListOf<String?>()
        val http = connect(Url("https://127.0.0.1:${server.url.port}/"), "anna", "secret") {
            install(Trouble().apply {
                before = {
                    sent += it.headers["Authorization"]
                    throw IOException("far enough")
                }
            }.plugin)
        }
        val port = server.url.port
        for (other in listOf("http://127.0.0.1:$port/", "https://localhost:$port/", "https://127.0.0.1:1/", "https://127.0.0.1:$port/"))
            runCatching { http.get(other) }
        http.close()
        assertEquals(listOf(null, null, null), sent.take(3))
        assertNotNull(sent[3])
    }

    companion object {
        val server = TestServer(checkNotNull(System.getenv("DAV_TEST")) { "run it with tests/client/for_connect.py" })
    }
}

/** A calendar that behaves like the one of Android, but only knows titles. */
class Memory(override val readOnly: Boolean) : LocalCollection<Memory.Event>, Items<Memory.Event> {
    val items = mutableListOf<Event>()
    private var number = 0L
    override val local get() = this

    inner class Event(var uid: String, var title: String) : LocalResource {
        override val id = ++number
        override var fileName: String? = null
        override var eTag: String? = null
        override val scheduleTag = null
        override var flags = 0
        var dirty = false
        var deleted = false

        fun change(to: String) { title = to; dirty = true }
        fun delete() { deleted = true; dirty = true }
        fun text() = "BEGIN:VCALENDAR\r\nVERSION:2.0\r\nPRODID:-//Synthetic fixture//EN\r\nBEGIN:VEVENT\r\nUID:$uid\r\n" +
                "DTSTAMP:20261215T0000${"%02d".format(++number % 60)}Z\r\nDTSTART:20270115T100000Z\r\nSUMMARY:$title\r\nEND:VEVENT\r\nEND:VCALENDAR\r\n"

        override suspend fun clearDirty(fileName: Optional<String>, eTag: String?, scheduleTag: String?) {
            fileName.ifPresent { this.fileName = it }
            this.eTag = eTag
            dirty = false
        }
        override suspend fun updateFlags(flags: Int) { this.flags = flags }
        override suspend fun updateUid(uid: String) { this.uid = uid }
        override suspend fun updateSequence(sequence: Int) = Unit
        override suspend fun deleteLocal() { items.remove(this) }
        override suspend fun resetDeleted() { deleted = false }
        override fun getDebugSummary() = title
        override fun getViewUri(context: Context) = null
    }

    operator fun get(title: String) = items.single { it.title == title && !it.deleted }

    /** An event that was deleted on the server so long ago that the server no longer says so. */
    fun forgotten() {
        items += Event("forgotten", "Forgotten").also {
            it.fileName = "forgotten.ics"
            it.eTag = "old"
            it.flags = LocalResource.FLAG_REMOTELY_PRESENT
        }
    }

    fun write(title: String) { items += Event("event-${System.nanoTime()}-${++number}", title).also { it.dirty = true } }

    override val dbCollectionId = null
    override var lastSyncState: SyncState? = null
    override fun findDeleted() = items.filter { it.deleted }.asFlow()
    override fun findDirty() = items.filter { it.dirty && !it.deleted }.asFlow()
    override suspend fun findByName(name: String) = items.find { it.fileName == name }
    override suspend fun markNotDirty(flags: Int) = items.filter { !it.dirty }.onEach { it.flags = flags }.size
    override suspend fun removeNotDirtyMarked(flags: Int) =
        items.filter { !it.dirty && it.flags == flags }.also { items.removeAll(it) }.size
    override suspend fun forgetETags() = items.forEach { it.eTag = null }
    override fun countAll() = items.size
    override fun countDeleted() = items.count { it.deleted }
    override fun countModified() = items.count { it.dirty && !it.deleted }
    override fun countDirty() = items.count { it.dirty }

    override suspend fun notListed() = items.count { !it.dirty && it.flags == 0 }
    override suspend fun outgoing(item: Event, abilities: Capabilities) =
        Outgoing("${item.uid}.ics", TextContent(item.text(), DavCalendar.MIME_ICALENDAR_UTF8))
    override suspend fun changedSince(item: Event, out: Outgoing) = !sameContent(item.text(), out.text)
    override suspend fun changedHere(item: Event) = item.dirty || item.deleted
    override suspend fun sent(item: Event, out: Outgoing, fileName: String, eTag: String?, scheduleTag: String?) {
        val changed = changedSince(item, out)
        item.clearDirty(Optional.of(fileName), eTag, null)
        item.dirty = changed
    }
    override suspend fun save(fileName: String, theirs: MultiGetItem, item: Event?): Boolean {
        fun line(name: String) = theirs.content.lines().first { it.startsWith("$name:") }.substringAfter(':')
        if (line("SUMMARY") == "BROKEN")
            throw UnreadableItem()
        val event = item ?: Event(line("UID"), "").also { items += it }
        event.title = line("SUMMARY")
        event.fileName = fileName
        event.eTag = theirs.eTag
        event.flags = LocalResource.FLAG_REMOTELY_PRESENT
        event.dirty = false
        event.deleted = false
        return true
    }
}
