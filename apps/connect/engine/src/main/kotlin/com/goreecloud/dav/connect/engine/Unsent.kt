// SPDX-License-Identifier: GPL-3.0-only
package com.goreecloud.dav.connect.engine

import android.content.Context
import android.net.Uri
import android.provider.CalendarContract.Events
import android.provider.ContactsContract.Groups
import android.provider.ContactsContract.RawContacts

/**
 * What the person changed on this phone and the server does not have yet, as one number.
 *
 * Something can stay unsent for long, such as when the person still has to decide between two versions. Then the number stays
 * the same, and there is no reason to try again. Only the number is kept, nothing that the person wrote.
 */
internal class Unsent(private val context: Context) {
    private val kept = context.applicationContext.getSharedPreferences("unsent", Context.MODE_PRIVATE)

    /** 0 when there is nothing. */
    fun now(): Int {
        val main = context.getString(R.string.connect_account_type)
        val book = context.getString(R.string.connect_book_type)
        val found = rows(Events.CONTENT_URI, main, Events._ID, Events.DELETED, Events.TITLE, Events.DTSTART, Events.DTEND, Events.DURATION, Events.ALL_DAY,
                Events.EVENT_TIMEZONE, Events.RRULE, Events.RDATE, Events.EXDATE, Events.EVENT_LOCATION, Events.DESCRIPTION, Events.STATUS, Events.AVAILABILITY, Events.ACCESS_LEVEL, Events.EVENT_COLOR) +
            rows(RawContacts.CONTENT_URI, book, RawContacts._ID, RawContacts.DELETED, RawContacts.VERSION) +
            rows(Groups.CONTENT_URI, book, Groups._ID, Groups.DELETED, Groups.VERSION)
        return if (found.isEmpty()) 0 else found.hashCode().takeIf { it != 0 } ?: 1
    }

    /** The three kinds call these columns the same. */
    private fun rows(all: Uri, type: String, vararg columns: String): List<String> = try {
        context.contentResolver.query(all, columns, "${Events.ACCOUNT_TYPE}=? AND (${Events.DIRTY}=1 OR ${Events.DELETED}=1)", arrayOf(type), Events._ID)?.use { at ->
            buildList { while (at.moveToNext()) add(columns.indices.joinToString("\u0000", "${all.path}\u0000") { at.getString(it) ?: "\u0001" }) }
        }
    } catch (_: SecurityException) {
        null        // Android does not let this app read them, or no longer
    } ?: emptyList()

    /** Whether there is something that was not tried yet. */
    fun isNew(now: Int): Boolean = now != 0 && now != kept.getInt("tried", 0)

    fun tried(now: Int) = kept.edit().putInt("tried", now).apply()
}
