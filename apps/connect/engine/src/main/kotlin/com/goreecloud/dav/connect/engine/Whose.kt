// SPDX-License-Identifier: GPL-3.0-only
package com.goreecloud.dav.connect.engine

import io.ktor.client.HttpClient
import io.ktor.client.request.get
import io.ktor.client.statement.bodyAsText
import io.ktor.http.URLBuilder
import io.ktor.http.Url
import io.ktor.http.appendPathSegments
import io.ktor.http.decodeURLPart
import io.ktor.http.encodedPath
import org.json.JSONException
import org.json.JSONObject
import java.io.IOException
import java.time.Instant

/** Who made a change, and when it reached the server. [device] is only known when it was another device of the same person. */
data class Someone(val name: String, val device: String? = null, val at: Instant? = null)

/** Whose a calendar is. [by] is null for one's own, and [othersWrite] says whether others may change that one. */
internal data class Belongs(val by: String?, val othersWrite: Boolean)

/** By the path of each calendar and address book. Empty when the server does not say. */
internal suspend fun whose(http: HttpClient, server: Url): Map<String, Belongs> {
    val told = ask(http, server, "places", null) ?: return emptyMap()
    return try {
        val all = told.getJSONArray("places")
        (0 until all.length()).map(all::getJSONObject).associate {
            it.getString("path") to Belongs(if (it.isNull("by")) null else shown(it.getString("by")), it.getBoolean("others_write"))
        }
    } catch (_: JSONException) {
        emptyMap()
    }
}

/**
 * Who changed or deleted [file] last. [me] is the name of this device.
 *
 * Null when nobody can say. This is only a help for the person: a conflict is kept with or without it.
 */
internal suspend fun lastChange(http: HttpClient, server: Url, collection: Url, file: String, me: String): Someone? = try {
    ask(http, server, "last-change", collection, file)?.let {
        val device = if (it.getBoolean("you")) shown(it.getString("device")) else null
        if (device == me) null else shown(it.getString("by"))?.let { name -> Someone(name, device, Instant.ofEpochSecond(it.getLong("at"))) }
    }
} catch (_: JSONException) {
    null
} catch (_: IOException) {
    null
}

private suspend fun ask(http: HttpClient, server: Url, what: String, collection: Url?, vararg more: String): JSONObject? {
    val address = URLBuilder(server).apply {
        encodedPath = "/.goreecloud/$what" + collection?.encodedPath?.trimEnd('/').orEmpty()
        if (more.isNotEmpty()) appendPathSegments(*more, encodeSlash = true)
    }.build()
    val answer = http.get(address)
    return if (answer.status.value == 200) try { JSONObject(answer.bodyAsText()) } catch (_: JSONException) { null } else null
}

/** A name goes on the screen, so it stays short and on one line. */
private fun shown(name: String): String? = name.filter { !it.isISOControl() }.trim().take(60).ifEmpty { null }

internal fun Url.plainPath() = encodedPath.decodeURLPart()
