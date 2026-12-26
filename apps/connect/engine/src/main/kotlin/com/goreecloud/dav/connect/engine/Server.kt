// SPDX-License-Identifier: GPL-3.0-only
package com.goreecloud.dav.connect.engine

import at.bitfire.dav4jvm.ktor.DavResource
import at.bitfire.dav4jvm.ktor.exception.HttpException
import at.bitfire.dav4jvm.ktor.exception.ServiceUnavailableException
import at.bitfire.dav4jvm.ktor.resolve
import at.bitfire.dav4jvm.ktor.responses
import at.bitfire.dav4jvm.ktor.selfResponse
import at.bitfire.dav4jvm.ktor.withTrailingSlash
import at.bitfire.dav4jvm.property.caldav.CalDAV
import at.bitfire.dav4jvm.property.caldav.CalendarColor
import at.bitfire.dav4jvm.property.caldav.CalendarHomeSet
import at.bitfire.dav4jvm.property.caldav.SupportedCalendarComponentSet
import at.bitfire.dav4jvm.property.carddav.AddressbookHomeSet
import at.bitfire.dav4jvm.property.carddav.CardDAV
import at.bitfire.dav4jvm.property.webdav.CurrentUserPrincipal
import at.bitfire.dav4jvm.property.webdav.CurrentUserPrivilegeSet
import at.bitfire.dav4jvm.property.webdav.DisplayName
import at.bitfire.dav4jvm.property.webdav.ResourceType
import at.bitfire.dav4jvm.property.webdav.WebDAV
import at.bitfire.davdroid.resource.remote.CalDavCollection
import at.bitfire.davdroid.resource.remote.CalendarQueryFilter
import at.bitfire.davdroid.resource.remote.CardDavCollection
import at.bitfire.davdroid.resource.remote.WebDavCollection
import at.bitfire.synctools.storage.LocalStorageException
import io.ktor.client.HttpClient
import io.ktor.client.HttpClientConfig
import io.ktor.client.engine.okhttp.OkHttp
import io.ktor.client.plugins.HttpTimeout
import io.ktor.client.plugins.api.createClientPlugin
import io.ktor.http.HttpHeaders
import io.ktor.http.URLProtocol
import io.ktor.http.Url
import kotlinx.coroutines.flow.toList
import java.io.IOException
import java.time.Instant
import java.util.Base64

/** Why a sync ended early. */
data class Stopped(val why: Why, val tryAgain: Instant? = null, val cause: Throwable? = null) {
    enum class Why { OFFLINE, SIGN_IN, NOT_ALLOWED, GONE, SERVER, PHONE, PERMISSION }

    companion object {
        fun because(e: Throwable): Stopped = when (e) {
            is ServiceUnavailableException -> Stopped(Why.SERVER, e.getDelayUntil(), e)
            is HttpException -> Stopped(when (e.statusCode) {
                401 -> Why.SIGN_IN
                403 -> Why.NOT_ALLOWED
                404, 410 -> Why.GONE
                else -> Why.SERVER
            }, cause = e)
            is IOException -> Stopped(Why.OFFLINE, cause = e)
            is LocalStorageException, is SecurityException -> Stopped(Why.PHONE, cause = e)
            else -> Stopped(Why.SERVER, cause = e)
        }
    }
}

/** Whether [other] is the same server, and is reached in the same way. */
private fun Url.sameServer(other: Url) = protocol == other.protocol && host.equals(other.host, ignoreCase = true) && port == other.port

/**
 * A connection that signs in to [server] with the password of this device.
 *
 * Only HTTPS, and the password goes only to that server, also when the server points elsewhere.
 */
fun connect(server: Url, user: String, password: String, more: HttpClientConfig<*>.() -> Unit = {}): HttpClient {
    require(server.protocol == URLProtocol.HTTPS || server.host == "127.0.0.1") { "only HTTPS" }
    val login = "Basic " + Base64.getEncoder().encodeToString("$user:$password".toByteArray())
    return HttpClient(OkHttp) {
        expectSuccess = false
        followRedirects = false     // dav4jvm does it, and then this decides about the login again
        install(HttpTimeout) {
            connectTimeoutMillis = 20_000
            socketTimeoutMillis = 60_000
            requestTimeoutMillis = 300_000
        }
        install(createClientPlugin("DeviceLogin") {
            onRequest { request, _ ->
                request.headers[HttpHeaders.UserAgent] = "GoreeCloud-DAV-Connect"
                if (server.sameServer(request.url.build()))
                    request.headers[HttpHeaders.Authorization] = login
            }
        })
        more()
    }
}

/** A calendar or address book on the server. */
data class RemoteCollection(
    val address: Url,
    val kind: Kind,
    val name: String?,
    val color: Int?,
    val mayWrite: Boolean,

    /** The name of the person who shares it. Null for one's own, and when the server does not say. */
    val by: String? = null,

    /** Whether others may change this one of one's own. */
    val othersWrite: Boolean = false
) {
    enum class Kind { EVENTS, CONTACTS }

    fun open(http: HttpClient): WebDavCollection = when (kind) {
        Kind.EVENTS -> CalDavCollection(http, address, CalendarQueryFilter(listOf("VEVENT")))
        Kind.CONTACTS -> CardDavCollection(http, address)
    }
}

/** Everything that this person may see on the server. */
suspend fun discover(http: HttpClient, server: Url): List<RemoteCollection> {
    fun here(from: Url, href: String): Url? = from.resolve(href)?.takeIf { it.sameServer(server) }?.withTrailingSlash()

    val start = server.withTrailingSlash()
    val person = DavResource(http, start).propfind(0, WebDAV.CurrentUserPrincipal).selfResponse()
        ?.get(CurrentUserPrincipal::class.java)?.href?.let { here(start, it) }
        ?: throw IOException("The server did not say who is signed in")
    val self = DavResource(http, person).propfind(0, CalDAV.CalendarHomeSet, CardDAV.AddressbookHomeSet).selfResponse()
    val homes = self?.get(CalendarHomeSet::class.java)?.hrefs.orEmpty() + self?.get(AddressbookHomeSet::class.java)?.hrefs.orEmpty()

    val whose = whose(http, server)
    return homes.mapNotNull { here(person, it) }.distinct().flatMap { home ->
        DavResource(http, home).propfind(
            1, WebDAV.ResourceType, WebDAV.DisplayName, WebDAV.CurrentUserPrivilegeSet, CalDAV.CalendarColor, CalDAV.SupportedCalendarComponentSet
        ).responses().toList().mapNotNull { found ->
            val types = found[ResourceType::class.java]?.types.orEmpty()
            val kind = when {
                CalDAV.Calendar in types && found[SupportedCalendarComponentSet::class.java]?.supportsEvents != false -> RemoteCollection.Kind.EVENTS
                CardDAV.Addressbook in types -> RemoteCollection.Kind.CONTACTS
                else -> return@mapNotNull null
            }
            val may = found[CurrentUserPrivilegeSet::class.java]
            val address = here(home, found.href.toString()) ?: return@mapNotNull null
            val belongs = whose[address.plainPath()]
            RemoteCollection(
                address = address,
                kind = kind,
                name = found[DisplayName::class.java]?.displayName?.takeIf { it.isNotBlank() },
                color = found[CalendarColor::class.java]?.color,
                mayWrite = may?.mayWriteContent == true,
                by = belongs?.by,
                othersWrite = belongs?.othersWrite == true
            )
        }
    }.distinctBy { it.address }
}
