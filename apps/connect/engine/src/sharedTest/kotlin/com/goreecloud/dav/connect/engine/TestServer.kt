// SPDX-License-Identifier: GPL-3.0-only
package com.goreecloud.dav.connect.engine

import io.ktor.client.HttpClient
import io.ktor.client.plugins.api.Send
import io.ktor.client.plugins.api.createClientPlugin
import io.ktor.client.request.HttpRequestBuilder
import io.ktor.http.Url
import org.json.JSONObject
import java.io.IOException
import java.util.concurrent.atomic.AtomicInteger

/** The real DAV server that tests/client/for_connect.py started. */
class TestServer(about: String) {
    private val about = JSONObject(about)
    val url = Url(this.about.getString("url"))

    /** Every test takes a new one. */
    fun place(kind: RemoteCollection.Kind): RemoteCollection {
        val number = next.getAndIncrement()
        check(number < about.getInt("places")) { "more places are needed in for_connect.py" }
        val letter = if (kind == RemoteCollection.Kind.EVENTS) "c" else "p"
        return RemoteCollection(Url("${url}anna/$letter$number/"), kind, "Test $number", null, mayWrite = true)
    }

    fun word(device: String): String = about.getString(device)

    private companion object {
        /** For all test classes together, because they use the same server. */
        val next = AtomicInteger()
    }

    fun connect(device: String, trouble: Trouble = Trouble(), word: String = word(device), user: String = about.getString("user")): HttpClient =
        connect(url, user, word) { install(trouble.plugin) }
}

/** Things that go wrong on the way, or happen in between. */
class Trouble {
    var before: (HttpRequestBuilder) -> Unit = {}
    var after: (HttpRequestBuilder) -> Unit = {}

    val plugin = createClientPlugin("Trouble") {
        on(Send) { request ->
            before(request)
            proceed(request).also { after(request) }
        }
    }

    fun none() {
        before = {}
        after = {}
    }

    /** The server does it, but this phone never hears so. */
    fun loseAnswerTo(method: String) {
        after = { if (it.method.value == method) throw IOException("made-up trouble") }
    }

    /** Runs [action] once, before the first request of this kind. */
    fun once(method: String, action: () -> Unit) {
        before = {
            if (it.method.value == method) {
                before = {}
                action()
            }
        }
    }
}
