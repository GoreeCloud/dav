// SPDX-License-Identifier: GPL-3.0-only
package com.goreecloud.dav.connect.engine

import com.goreecloud.dav.connect.engine.Conflict.Kind
import io.ktor.http.Url
import kotlinx.coroutines.runBlocking
import org.junit.After
import org.junit.Assert.assertEquals
import org.junit.Assert.assertThrows
import org.junit.Test
import org.junit.runner.RunWith
import org.robolectric.RobolectricTestRunner
import org.robolectric.RuntimeEnvironment
import java.time.Duration
import java.time.Instant

@RunWith(RobolectricTestRunner::class)
class ConflictsTest {
    private var now = Instant.parse("2026-12-25T10:00:00Z")
    private val store = StoredConflicts(RuntimeEnvironment.getApplication(), null) { now }
    private val one = Conflict("https://dav.example/anna/home/", "a.ics", Kind.CHANGED_TWICE, "mine", "theirs", "1", now)

    @After
    fun close() = store.close()

    private fun open() = runBlocking { store.open() }
    private fun rows() = store.readableDatabase.rawQuery("SELECT count(*) FROM conflict", null).use { it.moveToFirst(); it.getInt(0) }

    @Test
    fun `what was noticed is kept as it is`() = runBlocking {
        store.notice(one)
        store.notice(one.copy(fileName = "b.ics", kind = Kind.DELETED_HERE, mine = null, who = Someone("Anna", at = now)))
        store.notice(one.copy(fileName = "c.ics", kind = Kind.DELETED_THERE, theirs = null, theirETag = null))
        assertEquals(
            listOf(one.copy(id = 1), one.copy(id = 2, fileName = "b.ics", kind = Kind.DELETED_HERE, mine = null, who = Someone("Anna", at = now)),
                one.copy(id = 3, fileName = "c.ics", kind = Kind.DELETED_THERE, theirs = null, theirETag = null)),
            open()
        )
    }

    /** The first version of the app wrote these files. An update must not lose what is in them. */
    @Test
    fun `an update keeps what was there`() = runBlocking {
        val app = RuntimeEnvironment.getApplication()
        fun old(name: String, table: String, row: String, version: Int = 1) = app.openOrCreateDatabase(name, 0, null).use { it.execSQL(table); it.execSQL(row); it.version = version }
        old("old-conflicts.db", "CREATE TABLE conflict (id INTEGER PRIMARY KEY AUTOINCREMENT, collection TEXT NOT NULL, file TEXT NOT NULL, " +
                "kind TEXT NOT NULL, mine TEXT, theirs TEXT, their_etag TEXT, noticed INTEGER NOT NULL, settled INTEGER, choice TEXT)",
            "INSERT INTO conflict VALUES (7, '${one.collection}', 'a.ics', 'CHANGED_TWICE', 'mine', 'theirs', '1', ${now.toEpochMilli()}, NULL, NULL)")
        StoredConflicts(app, "old-conflicts.db").use {
            assertEquals(listOf(one.copy(id = 7)), it.open())
            it.update(one.copy(id = 7, who = Someone("Anna", "tablet")))
            assertEquals(Someone("Anna", "tablet"), it.open().single().who)
        }
        old("second-conflicts.db", "CREATE TABLE conflict (id INTEGER PRIMARY KEY AUTOINCREMENT, collection TEXT NOT NULL, file TEXT NOT NULL, " +
                "kind TEXT NOT NULL, mine TEXT, theirs TEXT, their_etag TEXT, noticed INTEGER NOT NULL, settled INTEGER, choice TEXT, who TEXT, who_device TEXT)",
            "INSERT INTO conflict VALUES (8, '${one.collection}', 'a.ics', 'CHANGED_TWICE', 'mine', 'theirs', '1', ${now.toEpochMilli()}, NULL, NULL, 'Anna', NULL)", 2)
        StoredConflicts(app, "second-conflicts.db").use { assertEquals(listOf(one.copy(id = 8, who = Someone("Anna"))), it.open()) }
        old("old-places.db", "CREATE TABLE place (address TEXT PRIMARY KEY, kind TEXT NOT NULL, name TEXT, color INTEGER, may_write INTEGER NOT NULL, " +
                "chosen INTEGER NOT NULL DEFAULT 0, shared INTEGER NOT NULL DEFAULT 1, synced INTEGER, stopped TEXT)",
            "INSERT INTO place VALUES ('${one.collection}', 'EVENTS', 'Home', 5, 1, 1, 1, 9, NULL)")
        Places(app, "old-places.db").use {
            val home = RemoteCollection(Url(one.collection), RemoteCollection.Kind.EVENTS, "Home", 5, true)
            assertEquals(listOf(Place(home, chosen = true, synced = Instant.ofEpochMilli(9))), it.all())
            val told = home.copy(by = "Anna", othersWrite = true)
            it.found(listOf(told))
            assertEquals(listOf(Place(told, chosen = true, synced = Instant.ofEpochMilli(9))), it.all())
        }
    }

    @Test
    fun `noticing the same again does not ask twice, but another version does`() = runBlocking {
        store.notice(one)
        store.notice(one.copy(mine = "mine, newer"))
        assertEquals(listOf("mine, newer"), open().map { it.mine })
        store.notice(one.copy(theirETag = "2"))
        assertEquals(2, open().size)
        // Nothing that was not allowed may push out something else that was not allowed.
        repeat(2) { store.notice(one.copy(kind = Kind.NOT_ALLOWED, theirETag = null, mine = "words $it")) }
        assertEquals(4, open().size)
    }

    @Test
    fun `a settled one stays for a year and is settled once`() = runBlocking {
        store.notice(one)
        val asked = open().single()
        store.settle(asked, Choice.THEIRS)
        assertEquals(emptyList<Conflict>() to 1, open() to rows())
        assertThrows(IllegalStateException::class.java) { runBlocking { store.settle(asked, Choice.MINE) } }

        store.notice(one)
        now += Duration.ofDays(365)
        store.settle(open().single(), Choice.MINE)
        assertEquals(2, rows())
        store.notice(one)
        now += Duration.ofMillis(1)
        store.settle(open().single(), Choice.MINE)
        assertEquals(2, rows())
        store.notice(one)
        now += Duration.ofDays(3650)
        assertEquals("an open one never ends by itself", 1, open().size)
    }
}
