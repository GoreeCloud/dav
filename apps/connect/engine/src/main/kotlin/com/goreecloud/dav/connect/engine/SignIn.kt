// SPDX-License-Identifier: GPL-3.0-only
// Based on the sign-in of GoreeCloud Notify for Android, Copyright (c) 2026 GoreeCloud, MIT License.
package com.goreecloud.dav.connect.engine

import com.nimbusds.jose.JOSEException
import com.nimbusds.jose.JWSAlgorithm
import com.nimbusds.jose.jwk.JWKSet
import com.nimbusds.jose.proc.BadJOSEException
import com.nimbusds.oauth2.sdk.AuthorizationCodeGrant
import com.nimbusds.oauth2.sdk.OAuth2Error
import com.nimbusds.oauth2.sdk.ParseException
import com.nimbusds.oauth2.sdk.ResponseType
import com.nimbusds.oauth2.sdk.Scope
import com.nimbusds.oauth2.sdk.TokenRequest
import com.nimbusds.oauth2.sdk.TokenRevocationRequest
import com.nimbusds.oauth2.sdk.http.HTTPRequest
import com.nimbusds.oauth2.sdk.http.HTTPResponse
import com.nimbusds.oauth2.sdk.id.ClientID
import com.nimbusds.oauth2.sdk.id.Issuer
import com.nimbusds.oauth2.sdk.id.State
import com.nimbusds.oauth2.sdk.pkce.CodeChallengeMethod
import com.nimbusds.oauth2.sdk.pkce.CodeVerifier
import com.nimbusds.oauth2.sdk.token.AccessToken
import com.nimbusds.openid.connect.sdk.AuthenticationRequest
import com.nimbusds.openid.connect.sdk.AuthenticationResponseParser
import com.nimbusds.openid.connect.sdk.Nonce
import com.nimbusds.openid.connect.sdk.OIDCTokenResponse
import com.nimbusds.openid.connect.sdk.OIDCTokenResponseParser
import com.nimbusds.openid.connect.sdk.validators.IDTokenValidator
import org.json.JSONException
import org.json.JSONObject
import java.io.ByteArrayOutputStream
import java.io.IOException
import java.io.InputStream
import java.net.HttpURLConnection
import java.net.URI
import java.net.URISyntaxException
import java.net.URL
import java.security.SecureRandom
import java.time.Instant
import java.util.Base64

enum class SignInProblem {
    /** This server does not say where people sign in. A device password still works. */
    NOT_SUPPORTED,
    CANCELLED, EXPIRED, REFUSED,

    /** Signed in, but nobody gave this person an account in DAV. */
    NO_ACCOUNT, TOO_MANY_DEVICES
}

/** Why signing in did not work. Holds no detail from the server. A lost connection is a plain IOException. */
class SignInException(val problem: SignInProblem) : IOException("Sign-in failed: $problem")

/** One Identity issuer, as its own metadata describes it. */
data class Identity(val issuer: String, val authorize: String, val token: String, val revoke: String, val keys: String)

/** A sign-in that is open in the browser. Works once, for ten minutes. */
data class PendingSignIn(
    val server: String, val identity: Identity, val state: String, val nonce: String, val verifier: String, val started: Long
) {
    override fun toString() = "PendingSignIn(redacted)"

    fun toJson(): String = JSONObject()
        .put("server", server).put("state", state).put("nonce", nonce).put("verifier", verifier).put("started", started)
        .put("issuer", identity.issuer).put("authorize", identity.authorize).put("token", identity.token)
        .put("revoke", identity.revoke).put("keys", identity.keys).toString()

    companion object {
        fun of(text: String) = JSONObject(text).run {
            PendingSignIn(
                getString("server"),
                Identity(getString("issuer"), getString("authorize"), getString("token"), getString("revoke"), getString("keys")),
                getString("state"), getString("nonce"), getString("verifier"), getLong("started")
            )
        }
    }
}

/**
 * What stays on this phone after signing in: a password that opens DAV for this phone only. The full name and the
 * email address are what Identity said, to show them. They are null after signing in with a device password.
 */
data class DeviceLogin(
    val server: String, val user: String, val password: String, val name: String, val until: Instant,
    val fullName: String? = null, val email: String? = null, val issuer: String? = null
) {
    override fun toString() = "DeviceLogin(redacted)"

    fun toJson(): String = JSONObject().put("server", server).put("user", user).put("password", password)
        .put("name", name).put("until", until.epochSecond)
        .put("full_name", fullName).put("email", email).put("issuer", issuer).toString()

    companion object {
        fun of(text: String) = JSONObject(text).run {
            fun maybe(key: String) = if (has(key)) getString(key) else null
            DeviceLogin(getString("server"), getString("user"), getString("password"), getString("name"), Instant.ofEpochSecond(getLong("until")),
                maybe("full_name"), maybe("email"), maybe("issuer"))
        }
    }
}

/**
 * The address of someone's own DAV server, from "dav.example.org" or a full https address. Null when it is
 * not usable. Unencrypted local addresses are only for the tests of this engine.
 */
fun serverAddress(text: String, allowLocalHttp: Boolean = false): String? {
    val typed = text.trim().trimEnd('/')
    if (typed.isEmpty() || typed.length > 300 || text.trim().endsWith("://"))
        return null
    val uri = try {
        URI(if ("://" in typed) typed else "https://$typed")
    } catch (_: URISyntaxException) {
        return null
    }
    val scheme = uri.scheme?.lowercase()
    val host = uri.host?.lowercase() ?: return null
    if (uri.rawUserInfo != null || uri.rawQuery != null || uri.rawFragment != null || !uri.rawPath.isNullOrEmpty())
        return null
    if (scheme != "https" && !(scheme == "http" && allowLocalHttp && host == "127.0.0.1"))
        return null
    if (uri.port == 0 || uri.port > 65535)
        return null
    return "$scheme://$host" + if (uri.port < 0) "" else ":${uri.port}"
}

/** A name for this phone that DAV accepts. The end differs each time, so that signing in again always works. */
fun deviceName(model: String, random: SecureRandom = SecureRandom()): String {
    val plain = model.map { if (it in 'a'..'z' || it in 'A'..'Z' || it in '0'..'9') it else '-' }.joinToString("")
        .replace(Regex("-+"), "-").trim('-').take(60).trimEnd('-').ifEmpty { "phone" }
    return "$plain-%04x".format(random.nextInt(0x10000))
}

/**
 * Signs a person in through GoreeCloud Identity with the phone's own browser: OpenID Connect, authorization
 * code and PKCE (RFC 8252). The app never sees the password. It uses the sign-in once, to get a password for
 * this phone from DAV, and then gives it back. Nimbus does the protocol and signature work.
 *
 * Blocking calls; use from a background thread.
 */
class SignIn(private val redirect: URI, private val now: () -> Long = System::currentTimeMillis, private val allowLocalHttp: Boolean = false) {

    /** Asks the DAV server where people sign in, then reads that issuer's own metadata. */
    fun discover(server: String): Identity {
        val about = fetch("$server/.well-known/oauth-protected-resource") ?: notSupported()
        val issuers = about.optJSONArray("authorization_servers")
        // The document has to be about the address that the person typed (RFC 9728, section 3.3).
        if (about.optString("resource") != server || issuers == null || issuers.length() != 1) notSupported()
        val issuer = issuers.optString(0)
        val at = try { URI(issuer) } catch (_: URISyntaxException) { notSupported() }
        val place = "${at.scheme}://${at.rawAuthority}"
        if (serverAddress(place, allowLocalHttp) != place || at.rawQuery != null || at.rawFragment != null || issuer.endsWith("/") || ".." in issuer)
            notSupported()
        val metadata = fetch("$issuer/.well-known/openid-configuration") ?: notSupported()
        if (metadata.optString("issuer") != issuer) notSupported()
        // Every address belongs to this issuer, so a code or token cannot be sent to another one.
        fun endpoint(name: String) = metadata.optString(name).takeIf { it.startsWith("$issuer/") && ".." !in it } ?: notSupported()
        return Identity(issuer, endpoint("authorization_endpoint"), endpoint("token_endpoint"), endpoint("revocation_endpoint"), endpoint("jwks_uri"))
    }

    /** The address to open in the browser, and what is needed to finish afterwards. */
    fun begin(server: String, identity: Identity): Pair<URI, PendingSignIn> {
        val state = State()
        val nonce = Nonce()
        val verifier = CodeVerifier()
        // Identity adds the name and the email address by itself. It refuses a request for anything else than this.
        val request = AuthenticationRequest.Builder(ResponseType.CODE, Scope("openid", SCOPE), CLIENT, redirect).endpointURI(URI(identity.authorize))
            .state(state).nonce(nonce).codeChallenge(verifier, CodeChallengeMethod.S256)
            .maxAge(FRESH_SECONDS)      // DAV makes a new password only after a recent sign-in
            .build()
        return request.toURI() to PendingSignIn(server, identity, state.value, nonce.value, verifier.value, now())
    }

    /**
     * Finishes with the address that the browser returned. The caller has already forgotten the pending
     * sign-in, so that one answer works once.
     */
    fun finish(pending: PendingSignIn, answer: URI, name: String): DeviceLogin {
        val (access, refresh, person) = tokens(pending, answer)
        try {
            return makePassword(pending.server, access, name).copy(
                fullName = person.getStringClaim("name"), email = person.getStringClaim("email"), issuer = pending.identity.issuer)
        } finally {
            // The phone keeps only its own password. When this fails, the tokens end by themselves in minutes.
            try {
                send(TokenRevocationRequest(URI(pending.identity.revoke), CLIENT, refresh ?: access).toHTTPRequest())
            } catch (_: IOException) {
            }
        }
    }

    private fun tokens(pending: PendingSignIn, answer: URI) = attempt {
        val response = AuthenticationResponseParser.parse(answer)
        // Any app can open this address. Only the browser that we sent has the matching state.
        if (response.state == null || response.state != State(pending.state)) throw SignInException(SignInProblem.EXPIRED)
        if (now() - pending.started !in 0..LIFETIME_MS) throw SignInException(SignInProblem.EXPIRED)
        if (response.issuer != null && response.issuer.value != pending.identity.issuer) refused()
        if (!response.indicatesSuccess()) {
            val code = response.toErrorResponse().errorObject?.code
            throw SignInException(if (code == OAuth2Error.ACCESS_DENIED.code) SignInProblem.CANCELLED else SignInProblem.REFUSED)
        }
        val code = response.toSuccessResponse().authorizationCode ?: refused()
        val exchange = TokenRequest.Builder(URI(pending.identity.token), CLIENT, AuthorizationCodeGrant(code, redirect, CodeVerifier(pending.verifier))).build()
        val parsed = OIDCTokenResponseParser.parse(send(exchange.toHTTPRequest()))
        if (!parsed.indicatesSuccess()) refused()
        val granted = (parsed.toSuccessResponse() as OIDCTokenResponse).oidcTokens
        val keys = fetch(pending.identity.keys) ?: refused()
        val person = IDTokenValidator(Issuer(pending.identity.issuer), CLIENT, JWSAlgorithm.RS256, JWKSet.parse(keys.toString()))
            .validate(granted.idToken, Nonce(pending.nonce))
        Triple(granted.accessToken, granted.refreshToken, person)
    }

    private fun makePassword(server: String, access: AccessToken, name: String): DeviceLogin {
        val connection = open("$server/.goreecloud/devices")
        try {
            connection.requestMethod = "POST"
            connection.doOutput = true
            connection.setRequestProperty("Authorization", access.toAuthorizationHeader())
            connection.setRequestProperty("Content-Type", "application/json")
            connection.outputStream.use {
                it.write(JSONObject().put("name", name).put("access", "full").put("days", DAYS).toString().toByteArray())
            }
            return when (val code = connection.responseCode) {
                201 -> try {
                    val made = JSONObject(connection.inputStream.use { it.readText() })
                    DeviceLogin(server, made.getString("user"), made.getString("password"), name, Instant.ofEpochSecond(made.getLong("expires_at")))
                } catch (_: JSONException) {
                    refused()
                }
                403 -> throw SignInException(SignInProblem.NO_ACCOUNT)
                409 -> throw SignInException(SignInProblem.TOO_MANY_DEVICES)
                in 500..599 -> throw IOException("Server unavailable: $code")
                else -> refused()
            }
        } finally {
            connection.disconnect()
        }
    }

    /** Uses a device password that someone made elsewhere. Asks the server whether it works. */
    fun withPassword(server: String, user: String, password: String): DeviceLogin {
        val own = own("GET", server, user, password) ?: refused()
        return try {
            DeviceLogin(server, own.getString("user"), password, own.getString("name"), Instant.ofEpochSecond(own.getLong("expires_at")))
        } catch (_: JSONException) {
            refused()
        }
    }

    /** Withdraws the password of this phone at the server, so that it opens nothing any more. */
    fun signOut(login: DeviceLogin) {
        own("DELETE", login.server, login.user, login.password)
    }

    /** Null when the server does not know this password (any more). */
    private fun own(method: String, server: String, user: String, password: String): JSONObject? {
        if (serverAddress(server, allowLocalHttp) != server) notSupported()
        val connection = open("$server/.goreecloud/device")
        try {
            connection.requestMethod = method
            connection.setRequestProperty("Authorization", "Basic " + Base64.getEncoder().encodeToString("$user:$password".toByteArray()))
            return when (val code = connection.responseCode) {
                200 -> try { JSONObject(connection.inputStream.use { it.readText() }) } catch (_: JSONException) { refused() }
                204 -> JSONObject()
                401 -> null
                404 -> notSupported()
                else -> throw IOException("Server unavailable: $code")
            }
        } finally {
            connection.disconnect()
        }
    }

    private fun open(url: String) = (URL(url).openConnection() as HttpURLConnection).apply {
        connectTimeout = 10_000
        readTimeout = 15_000
        instanceFollowRedirects = false
        useCaches = false
        setRequestProperty("Accept", "application/json")
    }

    /** A public document, read without credentials. Null when the server answers but has none. */
    private fun fetch(url: String): JSONObject? {
        val connection = open(url)
        try {
            return when (connection.responseCode) {
                200 -> JSONObject(connection.inputStream.use { it.readText() })
                in 500..599 -> throw IOException("Server unavailable")
                else -> null
            }
        } catch (_: JSONException) {
            return null
        } finally {
            connection.disconnect()
        }
    }

    /** Reads only so much, so that a faulty server cannot fill the phone's memory. */
    private fun InputStream.readText(): String {
        val out = ByteArrayOutputStream()
        val chunk = ByteArray(8192)
        while (true) {
            val count = read(chunk)
            if (count < 0) return out.toString("UTF-8")
            out.write(chunk, 0, count)
            if (out.size() > MAX_ANSWER) throw IOException("Response too large")
        }
    }

    private fun send(request: HTTPRequest): HTTPResponse {
        request.connectTimeout = 10_000
        request.readTimeout = 15_000
        request.followRedirects = false
        return request.send()
    }

    private fun refused(): Nothing = throw SignInException(SignInProblem.REFUSED)
    private fun notSupported(): Nothing = throw SignInException(SignInProblem.NOT_SUPPORTED)

    /** Whatever cannot be read or checked is refused. The library's messages may hold content, so they stop here. */
    private fun <T> attempt(block: () -> T): T = try {
        block()
    } catch (_: ParseException) {
        refused()
    } catch (_: java.text.ParseException) {
        refused()
    } catch (_: BadJOSEException) {
        refused()
    } catch (_: JOSEException) {
        refused()
    } catch (_: IllegalArgumentException) {
        refused()
    }

    companion object {
        /** Public name of this app at every Identity. Not a secret; an installed app cannot keep one. */
        val CLIENT = ClientID("dav-connect-android")
        const val SCOPE = "dav.devices.manage"
        const val LIFETIME_MS = 10 * 60_000L
        const val FRESH_SECONDS = 240
        const val DAYS = 366
        private const val MAX_ANSWER = 256 * 1024
    }
}
