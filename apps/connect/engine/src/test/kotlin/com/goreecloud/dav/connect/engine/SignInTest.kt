// SPDX-License-Identifier: GPL-3.0-only
// Based on the tests of GoreeCloud Notify for Android, Copyright (c) 2026 GoreeCloud, MIT License.
package com.goreecloud.dav.connect.engine

import com.nimbusds.jose.JWSAlgorithm
import com.nimbusds.jose.JWSHeader
import com.nimbusds.jose.crypto.RSASSASigner
import com.nimbusds.jose.jwk.JWKSet
import com.nimbusds.jose.jwk.RSAKey
import com.nimbusds.jose.jwk.gen.RSAKeyGenerator
import com.nimbusds.jwt.JWTClaimsSet
import com.nimbusds.jwt.SignedJWT
import com.sun.net.httpserver.HttpServer
import org.json.JSONObject
import org.junit.After
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertThrows
import org.junit.Assert.assertTrue
import org.junit.Before
import org.junit.Test
import org.junit.runner.RunWith
import org.robolectric.RobolectricTestRunner
import java.io.IOException
import java.net.InetSocketAddress
import java.net.URI
import java.net.URLDecoder
import java.security.MessageDigest
import java.time.Instant
import java.util.Base64
import java.util.Date
import java.util.concurrent.CopyOnWriteArrayList
import java.util.concurrent.Executors

/** Signs in at a stand-in for Identity and DAV on this computer, with throwaway keys. */
@RunWith(RobolectricTestRunner::class)
class SignInTest {
    private val pool = Executors.newCachedThreadPool()
    private val http = HttpServer.create(InetSocketAddress("127.0.0.1", 0), 0).apply { executor = pool }
    private val server = "http://127.0.0.1:${http.address.port}"
    private val issuer = "$server/realms/family"
    private val redirect = "com.goreecloud.dav.connect:/signed-in"
    private var clock = System.currentTimeMillis()
    private val signIn = SignIn(URI(redirect), { clock }, allowLocalHttp = true)

    private var resource = """{"resource":"$server","authorization_servers":["$issuer"]}"""
    private var metadata = JSONObject().put("issuer", issuer).put("authorization_endpoint", "$issuer/auth").put("token_endpoint", "$issuer/token")
        .put("revocation_endpoint", "$issuer/revoke").put("jwks_uri", "$issuer/certs")
    private var signing = key
    private var claims: (JWTClaimsSet.Builder) -> JWTClaimsSet.Builder = { it }
    private var nonce = ""
    private var answer: () -> Pair<Int, String> = { 200 to tokens() }
    private var made: () -> Pair<Int, String> = { 201 to device("made-up") }
    private var revoked: () -> Pair<Int, String> = { 200 to "" }

    private data class Asked(val path: String, val login: String?, val body: String) {
        val form get() = body.split('&').associate { it.substringBefore('=') to URLDecoder.decode(it.substringAfter('='), "UTF-8") }
    }
    private val asked = CopyOnWriteArrayList<Asked>()

    @Before
    fun open() {
        http.createContext("/") { exchange ->
            val path = exchange.requestURI.path
            val body = exchange.requestBody.readBytes().decodeToString()
            if (exchange.requestMethod != "GET")
                asked += Asked(path, exchange.requestHeaders.getFirst("Authorization"), body)
            val (code, text) = when (path) {
                "/.well-known/oauth-protected-resource" -> 200 to resource
                "/realms/family/.well-known/openid-configuration" -> 200 to metadata.toString()
                "/realms/family/certs" -> 200 to JWKSet(key.toPublicJWK()).toString()
                "/realms/family/token" -> answer()
                "/realms/family/revoke" -> revoked()
                "/.goreecloud/devices" -> made()
                else -> 404 to "{}"
            }
            exchange.responseHeaders.add("Content-Type", "application/json")
            exchange.sendResponseHeaders(code, if (text.isEmpty()) -1 else text.toByteArray().size.toLong())
            exchange.responseBody.use { it.write(text.toByteArray()) }
        }
        http.start()
    }

    @After
    fun close() {
        http.stop(0)
        pool.shutdownNow()
    }

    private fun device(word: String) = JSONObject().put("id", "1").put("name", "x").put("user", "anna").put("password", word).put("expires_at", 1_830_000_000).toString()

    private fun tokens(refresh: String? = "refresh-1"): String {
        val now = System.currentTimeMillis()
        val built = claims(
            JWTClaimsSet.Builder().issuer(issuer).subject("person-1").audience("dav-connect-android").claim("azp", "dav-connect-android").claim("nonce", nonce).claim("name", "Alex Morgan")
                .issueTime(Date(now)).expirationTime(Date(now + 60_000))
        ).build()
        val id = SignedJWT(JWSHeader.Builder(JWSAlgorithm.RS256).keyID(key.keyID).build(), built).apply { sign(RSASSASigner(signing)) }
        return JSONObject().put("access_token", "access-1").put("token_type", "Bearer").put("expires_in", 60).put("refresh_token", refresh).put("id_token", id.serialize()).toString()
    }

    private fun begin(): Pair<Map<String, String>, PendingSignIn> {
        val (address, pending) = signIn.begin(server, signIn.discover(server))
        assertTrue(address.toString().startsWith("$issuer/auth?"))
        nonce = pending.nonce
        return Asked("", null, address.rawQuery).form to pending
    }

    private fun back(pending: PendingSignIn, more: String = "code=c1") = URI("$redirect?$more&state=${pending.state}")
    private fun problem(block: () -> Unit) = assertThrows(SignInException::class.java, block).problem
    private fun finish(pending: PendingSignIn, answer: URI = back(pending)) = signIn.finish(pending, answer, "phone-0001")

    @Test
    fun `signing in ends with a password for this phone and nothing else`() {
        val (query, pending) = begin()
        assertEquals(listOf("code", "dav-connect-android", redirect, "S256", "240"),
            listOf("response_type", "client_id", "redirect_uri", "code_challenge_method", "max_age").map(query::get))
        assertEquals(setOf("openid", "profile", "email", "dav.devices.manage"), query["scope"]!!.split(' ').toSet())
        val restored = PendingSignIn.of(pending.toJson())
        assertEquals("survives the app being closed", pending, restored)

        val login = finish(restored)
        assertEquals(DeviceLogin(server, "anna", "made-up", "phone-0001", Instant.ofEpochSecond(1_830_000_000), "Alex Morgan", null, issuer), login)
        assertEquals(login, DeviceLogin.of(login.toJson()))
        assertEquals(listOf("/realms/family/token", "/.goreecloud/devices", "/realms/family/revoke"), asked.map { it.path })
        val (exchange, device, end) = asked
        assertEquals(listOf("authorization_code", "c1", redirect, "dav-connect-android"), listOf("grant_type", "code", "redirect_uri", "client_id").map(exchange.form::get))
        assertNull(exchange.login)
        val challenge = Base64.getUrlEncoder().withoutPadding().encodeToString(MessageDigest.getInstance("SHA-256").digest(exchange.form["code_verifier"]!!.toByteArray()))
        assertEquals("the verifier belongs to the challenge", query["code_challenge"], challenge)
        assertEquals("Bearer access-1", device.login)
        assertEquals(listOf("phone-0001", "full", 366), listOf("name", "access", "days").map(JSONObject(device.body)::get))
        assertEquals("the sign-in is given back", "refresh-1", end.form["token"])
        assertFalse("$login$pending".contains(Regex("made-up|${pending.verifier}|${pending.state}")))
    }

    @Test
    fun `the sign-in is given back even when DAV refuses`() {
        for ((code, wanted) in listOf(403 to SignInProblem.NO_ACCOUNT, 409 to SignInProblem.TOO_MANY_DEVICES, 401 to SignInProblem.REFUSED)) {
            asked.clear()
            made = { code to "{}" }
            assertEquals(wanted, problem { finish(begin().second) })
            assertEquals("/realms/family/revoke", asked.last().path)
        }
        made = { 503 to "{}" }
        assertFalse(assertThrows(IOException::class.java) { finish(begin().second) } is SignInException)
        made = { 201 to "[]" }
        assertEquals(SignInProblem.REFUSED, problem { finish(begin().second) })
        made = { 201 to device("p") }
        revoked = { 500 to "" }
        answer = { 200 to tokens(refresh = null) }
        asked.clear()
        assertEquals("a failed return does not cost the new password", "p", finish(begin().second).password)
        assertEquals("access-1", asked.last().form["token"])
    }

    @Test
    fun `answers that are not ours change nothing`() {
        val (_, pending) = begin()
        assertEquals(SignInProblem.EXPIRED, problem { finish(pending, URI("$redirect?code=c1&state=other")) })
        assertEquals(SignInProblem.EXPIRED, problem { finish(pending, URI("$redirect?code=c1")) })
        assertEquals(SignInProblem.REFUSED, problem { finish(pending, back(pending, "code=c1&iss=https%3A%2F%2Fevil.example")) })
        assertEquals(SignInProblem.REFUSED, problem { finish(pending, back(pending, "x=y")) })
        assertEquals(SignInProblem.CANCELLED, problem { finish(pending, back(pending, "error=access_denied")) })
        assertEquals(SignInProblem.REFUSED, problem { finish(pending, back(pending, "error=server_error")) })
        clock += SignIn.LIFETIME_MS + 1
        assertEquals(SignInProblem.EXPIRED, problem { finish(pending) })
        assertTrue("nothing was sent", asked.isEmpty())
    }

    @Test
    fun `tokens that do not prove the person make no password`() {
        val (_, pending) = begin()
        for ((name, change) in listOf<Pair<String, () -> Unit>>(
            "signature" to { signing = RSAKeyGenerator(2048).keyID(key.keyID).generate() },
            "nonce" to { claims = { it.claim("nonce", "other") } },
            "issuer" to { claims = { it.issuer("https://evil.example") } },
            "audience" to { claims = { it.audience("another-app") } },
            "time" to { claims = { it.expirationTime(Date(0)) } },
        )) {
            signing = key
            claims = { it }
            change()
            assertEquals(name, SignInProblem.REFUSED, problem { finish(pending) })
        }
        signing = key
        claims = { it }
        for (wrong in listOf(400 to """{"error":"invalid_grant"}""", 200 to "<html>", 200 to "{}")) {
            answer = { wrong }
            assertEquals(SignInProblem.REFUSED, problem { finish(pending) })
        }
        assertFalse(asked.any { it.path == "/.goreecloud/devices" })
    }

    @Test
    fun `only the Identity that its server names is used`() {
        fun refused(label: String) = assertEquals(label, SignInProblem.NOT_SUPPORTED, problem { signIn.discover(server) })
        val good = resource
        for ((label, text) in listOf(
            "another server's document" to good.replace("\"$server\"", "\"https://dav.example.org\""),
            "no issuer" to """{"resource":"$server"}""",
            "two issuers" to """{"resource":"$server","authorization_servers":["$issuer","$issuer"]}""",
            "unencrypted issuer" to """{"resource":"$server","authorization_servers":["http://identity.example.org/realms/family"]}""",
            "someone in front of the name" to """{"resource":"$server","authorization_servers":["https://a@identity.example.org/realms/family"]}""",
            "nonsense" to "[]",
        )) {
            resource = text
            refused(label)
        }
        resource = good
        for (name in listOf("issuer", "authorization_endpoint", "token_endpoint", "revocation_endpoint", "jwks_uri")) {
            val before = metadata.getString(name)
            for (value in listOf("https://evil.example/realms/family/x", "$issuer.evil.example/x", "$issuer/../x", null)) {
                metadata.put(name, value)
                refused("$name $value")
            }
            metadata.put(name, before)
        }
        assertEquals("$issuer/token", signIn.discover(server).token)
    }

    @Test
    fun addresses() {
        for ((typed, wanted) in listOf(
            "dav.example.org" to "https://dav.example.org", " https://DAV.example.org/ " to "https://dav.example.org",
            "dav.example.org:8443" to "https://dav.example.org:8443", "http://dav.example.org" to null, "http://127.0.0.1:1" to null,
            "https://a@dav.example.org" to null, "https://dav.example.org/path" to null, "https://dav.example.org?x" to null,
            "https://" to null, "" to null, "a b" to null, "ftp://dav.example.org" to null, "dav.example.org:0" to null
        ))
            assertEquals(typed, wanted, serverAddress(typed))
    }

    @Test
    fun `names for this phone`() {
        val allowed = Regex("[A-Za-z0-9][A-Za-z0-9_.-]{0,127}")
        for (model in listOf("moto g - 2025", "", "  ", "Ünïcode 😀", "x".repeat(500), "---"))
            assertTrue(model, allowed.matches(deviceName(model)))
        assertTrue(deviceName("moto g - 2025").startsWith("moto-g-2025-"))
        assertTrue("differs each time", List(8) { deviceName("a") }.toSet().size > 1)
    }

    /** With the real DAV server. */
    @Test
    fun `a device password works until this phone signs out`() {
        val real = JSONObject(System.getenv("DAV_TEST")!!)
        val at = real.getString("url").trimEnd('/')
        val word = real.getString("spare")
        assertEquals(SignInProblem.REFUSED, problem { signIn.withPassword(at, "anna", word + "x") })
        assertEquals(SignInProblem.REFUSED, problem { signIn.withPassword(at, "ben", word) })
        val login = signIn.withPassword(at, "anna", word)
        assertEquals(listOf(at, "anna", word, "spare"), listOf(login.server, login.user, login.password, login.name))
        assertTrue(login.until > Instant.now())
        signIn.signOut(login)
        assertEquals(SignInProblem.REFUSED, problem { signIn.withPassword(at, "anna", word) })
        signIn.signOut(login)       // twice does no harm
        assertEquals("this test server has no Identity", SignInProblem.NOT_SUPPORTED, problem { signIn.discover(at) })
    }

    private companion object {
        val key: RSAKey = RSAKeyGenerator(2048).keyID("k1").generate()
    }
}
