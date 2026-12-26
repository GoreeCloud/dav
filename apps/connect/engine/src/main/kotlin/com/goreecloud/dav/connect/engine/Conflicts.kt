// SPDX-License-Identifier: GPL-3.0-only
package com.goreecloud.dav.connect.engine

import android.content.ContentValues
import android.content.Context
import android.database.sqlite.SQLiteDatabase
import android.database.sqlite.SQLiteOpenHelper
import at.bitfire.dav4jvm.ktor.exception.HttpException
import at.bitfire.davdroid.resource.remote.WebDavCollection
import io.ktor.http.ContentType
import io.ktor.http.content.TextContent
import java.time.Duration
import java.time.Instant
import java.util.UUID

/**
 * Something that needs the person. [mine] is what this phone had and [theirs] what the server has.
 * Null means deleted. The calendar already shows the server's version.
 */
data class Conflict(
    val collection: String,
    val fileName: String,
    val kind: Kind,
    val mine: String?,
    val theirs: String?,
    val theirETag: String?,
    val noticed: Instant = Instant.now(),
    val id: Long = 0,

    /** Who made the server's version, or deleted it. Null when nobody can say. */
    val who: Someone? = null
) {
    enum class Kind { CHANGED_TWICE, DELETED_HERE, DELETED_THERE, NOT_ALLOWED }
}

enum class Choice { MINE, THEIRS, BOTH }

enum class Outcome {
    DONE,

    /** The server's version changed once more. The conflict now shows the new one. */
    CHANGED_AGAIN
}

interface Conflicts {
    /** Keeps [conflict]. A second notice about the same version of the same item replaces the first. */
    suspend fun notice(conflict: Conflict)

    suspend fun open(): List<Conflict>

    suspend fun update(conflict: Conflict)

    suspend fun settle(conflict: Conflict, choice: Choice)

    /** Also the settled ones. */
    suspend fun forget()
}

/** Carries out what the person decided. The next sync brings the result into the calendar. */
suspend fun Conflicts.decide(conflict: Conflict, choice: Choice, remote: WebDavCollection, who: suspend (file: String) -> Someone? = { null }): Outcome {
    val name = conflict.fileName
    val mine = conflict.mine
    require(choice == Choice.THEIRS || conflict.kind != Conflict.Kind.NOT_ALLOWED) { "this person may only read here" }
    require(choice != Choice.BOTH || conflict.kind == Conflict.Kind.CHANGED_TWICE) { "there are no two versions" }
    try {
        when (choice) {
            Choice.THEIRS -> Unit
            Choice.BOTH -> {
                // The same number for each try, so that trying again does not make a third event.
                val uid = UUID.nameUUIDFromBytes("${conflict.collection}\n$name\n${conflict.id}\n$mine".toByteArray()).toString()
                try {
                    remote.createMember(uid + name.substring(name.lastIndexOf('.')), content(name, withNewUid(mine!!, uid)))
                } catch (e: HttpException) {
                    if (e.statusCode != 412) throw e
                }
            }
            Choice.MINE -> when {
                mine == null -> remote.deleteMember(name, ifETag = checkNotNull(conflict.theirETag))
                conflict.theirETag == null -> remote.createMember(name, content(name, mine))
                else -> remote.updateMember(name, content(name, mine), ifETag = conflict.theirETag)
            }
        }
    } catch (e: HttpException) {
        if (e.statusCode != 412 && e.statusCode !in GONE)
            throw e
        val now = remote.get(name, remote.queryCapabilities().capabilities)
        // When it is what the person wants, it arrived earlier, but the answer got lost.
        if (if (mine == null || now == null) mine != now?.content else !sameContent(mine, now.content)) {
            update(conflict.copy(theirs = now?.content, theirETag = now?.eTag, who = who(name)))
            return Outcome.CHANGED_AGAIN
        }
    }
    settle(conflict, choice)
    return Outcome.DONE
}

private fun content(name: String, text: String) =
    TextContent(text, if (name.endsWith(".vcf")) ContentType("text", "vcard") else ContentType("text", "calendar"))

/** Keeps conflicts in a file that only this app can read, for a year after they were settled. */
class StoredConflicts(context: Context, name: String? = "conflicts.db", private val now: () -> Instant = Instant::now) :
    SQLiteOpenHelper(context, name, null, 3), Conflicts {

    override fun onCreate(db: SQLiteDatabase) = db.execSQL(
        "CREATE TABLE conflict (id INTEGER PRIMARY KEY AUTOINCREMENT, collection TEXT NOT NULL, file TEXT NOT NULL, " +
                "kind TEXT NOT NULL, mine TEXT, theirs TEXT, their_etag TEXT, noticed INTEGER NOT NULL, settled INTEGER, choice TEXT, who TEXT, who_device TEXT, who_at INTEGER)"
    )

    override fun onUpgrade(db: SQLiteDatabase, old: Int, new: Int) {
        if (old < 2) {
            db.execSQL("ALTER TABLE conflict ADD COLUMN who TEXT")
            db.execSQL("ALTER TABLE conflict ADD COLUMN who_device TEXT")
        }
        if (old < 3)
            db.execSQL("ALTER TABLE conflict ADD COLUMN who_at INTEGER")
    }

    override suspend fun notice(conflict: Conflict) {
        val db = writableDatabase
        db.beginTransaction()
        try {
            db.delete(
                "conflict", "settled IS NULL AND collection=? AND file=? AND kind=? AND ifnull(their_etag,'')=? AND kind!=?",
                arrayOf(conflict.collection, conflict.fileName, conflict.kind.name, conflict.theirETag.orEmpty(), Conflict.Kind.NOT_ALLOWED.name)
            )
            db.insertOrThrow("conflict", null, values(conflict))
            db.setTransactionSuccessful()
        } finally {
            db.endTransaction()
        }
    }

    override suspend fun open(): List<Conflict> =
        readableDatabase.rawQuery(
            "SELECT collection, file, kind, mine, theirs, their_etag, noticed, id, who, who_device, who_at FROM conflict WHERE settled IS NULL ORDER BY noticed, id", null
        ).use { row ->
            buildList {
                while (row.moveToNext())
                    add(Conflict(
                        row.getString(0), row.getString(1), Conflict.Kind.valueOf(row.getString(2)),
                        row.getString(3), row.getString(4), row.getString(5), Instant.ofEpochMilli(row.getLong(6)), row.getLong(7),
                        row.getString(8)?.let { Someone(it, row.getString(9), if (row.isNull(10)) null else Instant.ofEpochMilli(row.getLong(10))) }
                    ))
            }
        }

    override suspend fun update(conflict: Conflict) = change(conflict, values(conflict))

    override suspend fun settle(conflict: Conflict, choice: Choice) {
        change(conflict, ContentValues().apply {
            put("settled", now().toEpochMilli())
            put("choice", choice.name)
        })
        writableDatabase.delete("conflict", "settled < ?", arrayOf(now().minus(KEPT).toEpochMilli().toString()))
    }

    override suspend fun forget() {
        writableDatabase.delete("conflict", null, null)
    }

    private fun change(conflict: Conflict, values: ContentValues) =
        check(writableDatabase.update("conflict", values, "id=? AND settled IS NULL", arrayOf(conflict.id.toString())) == 1) {
            "this conflict is already settled"
        }

    private fun values(conflict: Conflict) = ContentValues().apply {
        put("collection", conflict.collection)
        put("file", conflict.fileName)
        put("kind", conflict.kind.name)
        put("mine", conflict.mine)
        put("theirs", conflict.theirs)
        put("their_etag", conflict.theirETag)
        put("noticed", conflict.noticed.toEpochMilli())
        put("who", conflict.who?.name)
        put("who_device", conflict.who?.device)
        put("who_at", conflict.who?.at?.toEpochMilli())
    }

    private companion object {
        val KEPT: Duration = Duration.ofDays(365)
    }
}
