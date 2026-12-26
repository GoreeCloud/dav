// SPDX-License-Identifier: GPL-3.0-only
package com.goreecloud.dav.connect.engine

import android.content.ContentValues
import android.content.Context
import android.database.Cursor
import android.database.sqlite.SQLiteDatabase
import android.database.sqlite.SQLiteOpenHelper
import androidx.core.content.contentValuesOf
import io.ktor.http.Url
import java.time.Duration
import java.time.Instant

/** A calendar or address book of the server, and what the person wants with it on this phone. */
data class Place(
    val there: RemoteCollection,
    val chosen: Boolean = false,

    /** False when the server no longer shows it. What is on this phone stays until the person removes it. */
    val shared: Boolean = true,
    val synced: Instant? = null,
    val stopped: Stopped.Why? = null
)

/** One sync that did something. Or, without an address, a long wait for a connection that just ended. */
data class Run(
    val address: Url?,
    val at: Instant,
    val sent: Counts,
    val received: Counts,
    val conflicts: Int,
    val problems: Int,
    val waited: Duration? = null
)

/** Remembers what the person chose, and for a month what came and went. Counts only, no names of events or people. */
class Places(context: Context, name: String? = "places.db", private val now: () -> Instant = Instant::now) :
    SQLiteOpenHelper(context, name, null, 2) {

    override fun onCreate(db: SQLiteDatabase) {
        db.execSQL(
            "CREATE TABLE place (address TEXT PRIMARY KEY, kind TEXT NOT NULL, name TEXT, color INTEGER, may_write INTEGER NOT NULL, " +
                    "chosen INTEGER NOT NULL DEFAULT 0, shared INTEGER NOT NULL DEFAULT 1, synced INTEGER, stopped TEXT, " +
                    "owner TEXT, others_write INTEGER NOT NULL DEFAULT 0)")
        db.execSQL(
            "CREATE TABLE run (id INTEGER PRIMARY KEY AUTOINCREMENT, address TEXT, at INTEGER NOT NULL, sent TEXT NOT NULL, " +
                    "received TEXT NOT NULL, conflicts INTEGER NOT NULL, problems INTEGER NOT NULL, waited INTEGER)")
        db.execSQL("CREATE TABLE away (since INTEGER NOT NULL)")
    }

    override fun onUpgrade(db: SQLiteDatabase, old: Int, new: Int) {
        if (old < 2) {
            db.execSQL("ALTER TABLE place ADD COLUMN owner TEXT")
            db.execSQL("ALTER TABLE place ADD COLUMN others_write INTEGER NOT NULL DEFAULT 0")
        }
    }

    fun all(): List<Place> = rows(
        "SELECT address, kind, name, color, may_write, chosen, shared, synced, stopped, owner, others_write FROM place ORDER BY kind DESC, name COLLATE NOCASE, address") {
        Place(
            RemoteCollection(
                Url(it.getString(0)), RemoteCollection.Kind.valueOf(it.getString(1)), it.getString(2),
                if (it.isNull(3)) null else it.getInt(3), it.getInt(4) == 1, it.getString(9), it.getInt(10) == 1),
            it.getInt(5) == 1, it.getInt(6) == 1,
            if (it.isNull(7)) null else Instant.ofEpochMilli(it.getLong(7)),
            it.getString(8)?.let(Stopped.Why::valueOf)
        )
    }

    /**
     * Takes over what the server shows now. New ones wait until the person chooses them.
     *
     * @return the chosen ones that the server no longer shows, each only once
     */
    fun found(there: List<RemoteCollection>): List<Place> = changing { db ->
        val before = all()
        for (one in there) {
            val values = contentValuesOf(
                "kind" to one.kind.name, "name" to one.name, "color" to one.color, "may_write" to one.mayWrite, "shared" to true,
                "owner" to one.by, "others_write" to one.othersWrite)
            if (db.update("place", values, "address=?", arrayOf(one.address.toString())) == 0)
                db.insertOrThrow("place", null, values.apply { put("address", one.address.toString()) })
        }
        val missing = before.filter { old -> there.none { it.address == old.there.address } }
        for (old in missing)
            if (old.chosen)
                change(old.there.address, contentValuesOf("shared" to false))
            else
                db.delete("place", "address=?", arrayOf(old.there.address.toString()))
        missing.filter { it.chosen && it.shared }
    }

    fun choose(address: Url, chosen: Boolean) {
        change(address, contentValuesOf("chosen" to chosen, "synced" to null, "stopped" to null))
        writableDatabase.delete("place", "chosen=0 AND shared=0", null)
    }

    fun note(address: Url, report: SyncReport) = changing { db ->
        val at = now().toEpochMilli()
        val why = report.stopped?.why
        change(address, contentValuesOf("stopped" to why?.name).apply { if (why == null) put("synced", at) })
        if (report.copy(stopped = null) != SyncReport())
            db.insertOrThrow("run", null, contentValuesOf(
                "address" to address.toString(), "at" to at, "sent" to report.sent.text(), "received" to report.received.text(),
                "conflicts" to report.conflicts, "problems" to report.problems.size))
        db.delete("run", "at < ?", arrayOf((at - KEPT.toMillis()).toString()))
        Unit
    }

    /** Whether the server could be reached. Notes the end of a wait that a person may have noticed. */
    fun reached(yes: Boolean) = changing { db ->
        val at = now().toEpochMilli()
        val since = rows("SELECT since FROM away") { it.getLong(0) }.firstOrNull()
        if (!yes && since == null)
            db.insertOrThrow("away", null, contentValuesOf("since" to at))
        if (yes && since != null) {
            db.delete("away", null, null)
            if (at - since >= NOTICED.toMillis())
                db.insertOrThrow("run", null, contentValuesOf(
                    "at" to at, "sent" to Counts().text(), "received" to Counts().text(), "conflicts" to 0, "problems" to 0, "waited" to at - since))
        }
    }

    /** What came and went, the latest first. */
    fun history(): List<Run> = rows("SELECT address, at, sent, received, conflicts, problems, waited FROM run ORDER BY at DESC, id DESC") {
        Run(it.getString(0)?.let(::Url), Instant.ofEpochMilli(it.getLong(1)), counts(it.getString(2)), counts(it.getString(3)), it.getInt(4), it.getInt(5),
            if (it.isNull(6)) null else Duration.ofMillis(it.getLong(6)))
    }

    fun forget() = changing { db ->
        db.delete("place", null, null)
        db.delete("run", null, null)
        db.delete("away", null, null)
        Unit
    }

    private fun Counts.text() = "$added $changed $deleted"
    private fun counts(text: String) = text.split(' ').map(String::toInt).let { (added, changed, deleted) -> Counts(added, changed, deleted) }

    private fun change(address: Url, values: ContentValues) =
        check(writableDatabase.update("place", values, "address=?", arrayOf(address.toString())) == 1) { "unknown calendar or address book" }

    private fun <T> rows(query: String, read: (Cursor) -> T): List<T> =
        readableDatabase.rawQuery(query, null).use { row -> buildList { while (row.moveToNext()) add(read(row)) } }

    private fun <T> changing(block: (SQLiteDatabase) -> T): T {
        val db = writableDatabase
        db.beginTransaction()
        try {
            return block(db).also { db.setTransactionSuccessful() }
        } finally {
            db.endTransaction()
        }
    }

    private companion object {
        val KEPT: Duration = Duration.ofDays(30)
        val NOTICED: Duration = Duration.ofMinutes(10)
    }
}
