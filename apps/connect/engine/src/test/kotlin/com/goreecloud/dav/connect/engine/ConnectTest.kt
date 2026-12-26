// SPDX-License-Identifier: GPL-3.0-only
package com.goreecloud.dav.connect.engine

import com.goreecloud.dav.connect.engine.RemoteCollection.Kind
import com.goreecloud.dav.connect.engine.Stopped.Why
import io.ktor.http.Url
import kotlinx.coroutines.async
import kotlinx.coroutines.awaitAll
import kotlinx.coroutines.delay
import kotlinx.coroutines.runBlocking
import org.junit.After
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertNull
import org.junit.Assert.assertThrows
import org.junit.Assert.assertTrue
import org.junit.Test
import org.junit.runner.RunWith
import org.robolectric.RobolectricTestRunner
import org.robolectric.RuntimeEnvironment
import java.io.IOException
import java.time.Instant
import java.util.logging.Level
import java.util.logging.Logger

/** The app without screens and without Android's calendar, with the real DAV server. Made-up data only. */
@RunWith(RobolectricTestRunner::class)
class ConnectTest {
    private val events = server.place(Kind.EVENTS)
    private val other = server.place(Kind.EVENTS)
    private val people = server.place(Kind.CONTACTS)
    private var there: List<RemoteCollection>? = listOf(events, other, people)
    private val trouble = Trouble()
    private val phone = InMemory()
    private val secrets = object : Secrets {
        val kept = mutableMapOf<String, String>()
        override fun read(name: String) = kept[name]
        override fun write(name: String, secret: String?) { if (secret == null) kept -= name else kept[name] = secret }
    }
    private val places = Places(RuntimeEnvironment.getApplication(), null)
    private val conflicts = StoredConflicts(RuntimeEnvironment.getApplication(), null)
    private val withdrawn = mutableListOf<String>()
    private var withdraw: (DeviceLogin) -> Unit = { withdrawn += it.password }
    private val connect = Connect(phone, secrets, places, conflicts, { withdraw(it) },
        open = { server.connect("phone", trouble, it.password) }, find = { http, url -> there ?: discover(http, url) })
    private val me = DeviceLogin(server.url.toString().trimEnd('/'), "anna", server.word("phone"), "phone-0001", Instant.ofEpochSecond(1_830_000_000))

    /** A phone that only exists in memory. */
    private class InMemory : Phone {
        var account: String? = null
        val here = mutableMapOf<Url, Memory>()
        val denied = mutableSetOf<Kind>()
        val broken = mutableSetOf<Url>()
        val frozen = mutableListOf<Url>()
        var atOnce = 0
        var mostAtOnce = 0

        override fun allowed(kind: Kind) = kind !in denied
        override fun join(user: String) { account = account ?: user }
        override fun joined() = account != null
        override fun leave() {
            account = null
            here.clear()
        }
        override suspend fun <R> with(there: RemoteCollection, block: suspend (Items<*>) -> R): R {
            if (there.address in broken) throw SecurityException("made-up")
            mostAtOnce = maxOf(mostAtOnce, ++atOnce)
            delay(20)
            return block(here.getOrPut(there.address) { Memory(!there.mayWrite) }).also { atOnce-- }
        }
        override fun count(there: RemoteCollection) = here[there.address]?.countAll() ?: 0
        override fun unsent(there: RemoteCollection) = here[there.address]?.countDirty() ?: 0
        override suspend fun freeze(there: RemoteCollection) { frozen += there.address }
        override fun remove(there: RemoteCollection) { here -= there.address }
    }

    @After
    fun close() {
        places.close()
        conflicts.close()
    }

    private fun go(block: suspend () -> Unit) = runBlocking { block() }
    private suspend fun ready(vararg chosen: RemoteCollection) {
        connect.signedIn(me)
        assertNull(connect.look())
        for (one in chosen) connect.turnOn(one.address)
        assertNull(connect.sync())
    }
    private fun place(one: RemoteCollection) = connect.places().single { it.there.address == one.address }
    private fun offline() { trouble.before = { throw IOException("made-up: no connection") } }
    private val calendar get() = phone.here.getValue(events.address)
    private fun waiting() = Conflict(events.address.toString(), "a.ics", Conflict.Kind.NOT_ALLOWED, "mine", null, null)

    /** What the server has, seen by another phone. */
    private suspend fun titles(place: RemoteCollection = events) = Memory(false).also { tablet ->
        server.connect("tablet").use { assertNull(CollectionSync(place.address, place.open(it), tablet, conflicts).run().stopped) }
    }.items.map { it.title }.sorted()

    @Test
    fun `only what was chosen comes to this phone`() = go {
        there = null
        connect.signedIn(me)
        assertNull(connect.look())
        assertTrue(connect.places().size >= 40 && connect.places().none { it.chosen })
        assertNull(connect.sync())
        assertEquals(emptySet<Url>(), phone.here.keys)
        connect.turnOn(events.address)
        assertNull(connect.sync())
        assertEquals(setOf(events.address), phone.here.keys)
        assertNotNull(place(events).synced)

        calendar.write("Dentist")
        assertNull(connect.sync())
        assertEquals(listOf("Dentist"), titles())
        assertEquals(listOf(Triple(events.address, Counts(added = 1), Counts())), connect.history().map { Triple(it.address, it.sent, it.received) })
        assertNull(Connect.syncing.value)
    }

    @Test
    fun `nothing happens before anyone signed in`() = go {
        places.found(listOf(events))
        places.choose(events.address, true)
        assertNull(connect.sync())
        assertEquals(emptySet<Url>(), phone.here.keys)
    }

    @Test
    fun `a conflict says who it was`() = go {
        ready(events)
        calendar.write("Dentist")
        assertNull(connect.sync())
        val tablet = Memory(false)
        suspend fun there() = server.connect("tablet").use { assertNull(CollectionSync(events.address, events.open(it), tablet, conflicts).run().stopped) }
        there()
        tablet["Dentist"].change("Dentist at ten")
        there()
        calendar["Dentist"].change("Dentist at eleven")
        assertNull(connect.sync())
        val asked = connect.conflicts().single()
        assertEquals(Someone("Anna López", "tablet"), asked.who?.copy(at = null))

        // It changes once more before the person decides, this time from the spare phone.
        server.connect("spare").use { CollectionSync(events.address, events.open(it), tablet, conflicts).run() }
        tablet["Dentist at ten"].change("Dentist at twelve")
        server.connect("spare").use { CollectionSync(events.address, events.open(it), tablet, conflicts).run() }
        assertEquals(Outcome.CHANGED_AGAIN, connect.decide(asked, Choice.MINE))
        assertEquals(Someone("Anna López", "spare"), connect.conflicts().single().who?.copy(at = null))
    }

    @Test
    fun `what the server no longer shows stays here, but only to read`() = go {
        ready(events, other)
        calendar.write("Dentist")
        there = listOf(other)
        assertNull(connect.sync())
        assertEquals(listOf("Dentist"), calendar.items.map { it.title })
        assertEquals(listOf(events.address), phone.frozen)
        assertTrue(place(events).let { it.chosen && !it.shared })
        assertFalse("one that nobody chose is just gone", connect.places().any { it.there.address == people.address })
        assertNull(connect.sync())
        assertEquals("told once", listOf(events.address), phone.frozen)
        assertEquals(Left.UNSENT, connect.turnOff(events.address))

        there = listOf(events, other)
        assertNull(connect.sync())
        assertEquals(listOf("Dentist"), titles())

        there = listOf(other)
        connect.sync()
        assertEquals(Left.DONE, connect.turnOff(events.address))
        assertFalse(connect.places().any { it.there.address == events.address })
    }

    @Test
    fun `turning off sends the last changes first`() = go {
        ready(events, other)
        calendar.write("Dentist")
        offline()
        assertEquals(Left.UNSENT, connect.turnOff(events.address))
        assertTrue(events.address in phone.here && place(events).chosen)
        trouble.none()
        assertEquals(Left.DONE, connect.turnOff(events.address))
        assertFalse(events.address in phone.here || place(events).chosen)
        assertEquals(listOf("Dentist"), titles())
        assertNull(connect.sync())
        assertEquals(setOf(other.address), phone.here.keys)

        phone.here.getValue(other.address).write("Nobody needs this")
        offline()
        assertEquals(Left.DONE, connect.turnOff(other.address, evenUnsent = true))
        assertEquals(emptySet<Url>(), phone.here.keys)
        assertEquals(emptyList<String>(), titles(other))
    }

    @Test
    fun `signing out leaves nothing here and loses nothing`() = go {
        ready(events)
        calendar.write("Dentist")
        offline()
        assertEquals(Left.UNSENT, connect.signOut())
        trouble.none()
        withdraw = { throw IOException("made-up") }
        assertEquals(Left.OFFLINE, connect.signOut())
        assertEquals(listOf("Dentist"), titles())
        conflicts.notice(waiting())
        assertEquals("a conflict waits", Left.UNSENT, connect.signOut())
        assertTrue(connect.login == me && phone.joined() && events.address in phone.here)

        connect.decide(connect.conflicts().single(), Choice.THEIRS)
        withdraw = { withdrawn += it.password }
        assertEquals(Left.DONE, connect.signOut())
        nothingIsLeft()
        assertEquals(listOf(me.password), withdrawn)
        assertEquals(Left.DONE, connect.signOut())
    }

    private suspend fun nothingIsLeft() {
        assertEquals(emptyMap<String, String>() to null, secrets.kept to phone.account)
        assertEquals(emptyList<Any>(), connect.places() + connect.history() + connect.conflicts() + phone.here.keys)
    }

    @Test
    fun `signing out works without a connection if I say so`() = go {
        ready(events)
        calendar.write("Lost")
        conflicts.notice(waiting())
        offline()
        withdraw = { throw IOException("made-up") }
        assertEquals(Left.DONE, connect.signOut(evenUnsent = true))
        nothingIsLeft()
    }

    @Test
    fun `removing the account in Android's settings signs out`() = go {
        ready(events)
        phone.leave()
        assertNull(connect.sync())
        nothingIsLeft()
        assertEquals(listOf(me.password), withdrawn)
    }

    @Test
    fun `after a withdrawn password everything waits for a new one`() = go {
        ready(events, other)
        calendar.write("Dentist")
        connect.signedIn(me.copy(password = "wrong"))
        assertEquals("the old password is withdrawn", listOf(me.password), withdrawn)
        there = null
        assertEquals(Why.SIGN_IN, connect.sync()?.why)
        assertEquals(listOf(Why.SIGN_IN, Why.SIGN_IN), listOf(events, other).map { place(it).stopped })
        assertEquals(listOf("Dentist"), calendar.items.map { it.title })
        connect.signedIn(me)
        assertNull(connect.sync())
        assertEquals(listOf("Dentist"), titles())
        assertNull(place(events).stopped)
    }

    @Test
    fun `someone else cannot take over this phone`() = go {
        ready(events)
        for (someone in listOf(me.copy(user = "ben", password = "x"), me.copy(server = "https://other.example", password = "y")))
            assertThrows(IllegalStateException::class.java) { runBlocking { connect.signedIn(someone) } }
        assertEquals(me, connect.login)
        assertEquals("their new passwords are not left behind", listOf("x", "y"), withdrawn)
    }

    @Test
    fun `one that does not work leaves the others alone`() = go {
        ready(events, other, people)
        phone.denied += Kind.CONTACTS
        phone.broken += other.address
        calendar.write("Dentist")
        assertNotNull(connect.sync())
        assertEquals(listOf(null, Why.PHONE, Why.PERMISSION), listOf(events, other, people).map { place(it).stopped })
        assertEquals(listOf("Dentist"), titles())
        assertEquals(Left.PERMISSION, connect.turnOff(people.address))
        assertEquals(Left.PERMISSION, connect.signOut())
        assertTrue(place(people).chosen)
        phone.denied.clear()
        phone.broken.clear()
        assertNull(connect.sync())
        assertEquals(listOf(null, null, null), listOf(events, other, people).map { place(it).stopped })
    }

    @Test
    fun `two syncs never meet`() = go {
        ready(events, other)
        phone.mostAtOnce = 0
        runBlocking { List(4) { async { connect.sync() } }.awaitAll() }
        assertEquals(1, phone.mostAtOnce)
    }

    @Test
    fun `without a connection every calendar says so`() = go {
        ready(events, other)
        val before = place(events).synced
        there = null
        offline()
        assertEquals(Why.OFFLINE, connect.sync()?.why)
        assertEquals(listOf(Why.OFFLINE, Why.OFFLINE), listOf(events, other).map { place(it).stopped })
        assertEquals("the last success stays", before, place(events).synced)
        assertEquals("nothing came or went", emptyList<Run>(), connect.history())
        trouble.none()
        assertNull(connect.sync())
        assertEquals("a short break is not worth a word", emptyList<Run>(), connect.history())
    }

    @Test
    fun `the reused parts write nothing to the log`() {
        connect.places()
        for (name in listOf("at.bitfire.davdroid.resource.remote.CalDavCollection", "at.bitfire.dav4jvm", Logger.GLOBAL_LOGGER_NAME))
            assertFalse(name, Logger.getLogger(name).isLoggable(Level.SEVERE))
    }

    @Test
    fun `everyone hears about the end of a sync, and how far it is`() = go {
        ready(events)
        val ends = mutableListOf<Why?>()
        Connect.whenDone = { ends += it?.why }
        try {
            offline()
            connect.sync()
            trouble.none()
            val tablet = Memory(false)
            repeat(25) { tablet.write("Event $it") }
            server.connect("tablet").use { CollectionSync(events.address, events.open(it), tablet, conflicts).run() }
            val seen = mutableListOf<Pair<Int, Int>>()
            server.connect("phone").use { CollectionSync(events.address, events.open(it), calendar, conflicts) { done, of -> seen += done to of }.run() }
            assertEquals(listOf(0 to 25, 20 to 25), seen)
            assertEquals(mapOf(events.address to 25), connect.counts())
            connect.sync()
            assertEquals(listOf(Why.OFFLINE, null), ends)
        } finally {
            Connect.whenDone = null
        }
    }

    @Test
    fun `a long wait for a connection is part of the history`() {
        var now = Instant.parse("2026-12-25T10:00:00Z")
        Places(RuntimeEnvironment.getApplication(), null) { now }.use { some ->
            some.reached(false)
            now = now.plusSeconds(3 * 3600)
            some.reached(false)
            some.reached(true)
            some.reached(true)
            assertEquals(listOf(Run(null, now, Counts(), Counts(), 0, 0, java.time.Duration.ofHours(3))), some.history())
            some.reached(false)
            now = now.plusSeconds(599)
            some.reached(true)
            assertEquals(1, some.history().size)
        }
    }

    @Test
    fun `history ends after a month`() {
        var now = Instant.parse("2026-12-25T10:00:00Z")
        Places(RuntimeEnvironment.getApplication(), null) { now }.use { some ->
            some.found(listOf(events, people))
            some.note(events.address, SyncReport(Counts(1, 2, 3), Counts(4, 5, 6), mutableListOf(Problem("a.ics", 413)), 7))
            some.note(events.address, SyncReport())
            assertEquals(listOf(Run(events.address, now, Counts(1, 2, 3), Counts(4, 5, 6), 7, 1)), some.history())
            assertEquals(setOf(people, events), some.all().map { it.there }.toSet())
            now = now.plusSeconds(30 * 86_400)
            some.note(events.address, SyncReport())
            assertEquals(1, some.history().size)
            now = now.plusSeconds(1)
            some.note(events.address, SyncReport())
            assertEquals(0, some.history().size)
        }
    }

    private companion object {
        val server by lazy { TestServer(System.getenv("DAV_TEST")!!) }
    }
}
