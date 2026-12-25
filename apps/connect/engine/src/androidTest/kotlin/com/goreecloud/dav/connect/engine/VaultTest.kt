// SPDX-License-Identifier: GPL-3.0-only
package com.goreecloud.dav.connect.engine

import androidx.test.platform.app.InstrumentationRegistry
import org.junit.After
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Test
import java.io.File
import java.security.KeyStore
import java.time.Instant

/** The key store is part of Android, so this needs a real one. */
class VaultTest {
    private val context = InstrumentationRegistry.getInstrumentation().context
    private val vault = Vault(context)
    private val folder = File(context.noBackupFilesDir, "vault")

    @After
    fun clean() { folder.deleteRecursively() }

    @Test
    fun aSecretIsKeptEncryptedUntilItIsTakenAway() {
        assertNull(vault.read("login"))
        val login = DeviceLogin("https://dav.example.org", "anna", "dav-made-up", "phone-0001", Instant.ofEpochSecond(1_830_000_000))
        vault.write("login", login.toJson())
        assertEquals(login, DeviceLogin.of(Vault(context).read("login")!!))
        val file = File(folder, "login")
        val first = file.readBytes()
        assertFalse("dav-made-up" in String(first, Charsets.ISO_8859_1))
        vault.write("login", login.toJson())
        assertFalse("the same secret looks different each time", first.contentEquals(file.readBytes()))
        vault.write("login", null)
        assertNull(vault.read("login"))
        assertFalse(file.exists())
    }

    @Test
    fun aChangedOrSwappedFileOpensNothing() {
        vault.write("login", "one")
        vault.write("pending", "two")
        val login = File(folder, "login")
        val pending = File(folder, "pending")
        val right = login.readBytes()
        login.writeBytes(pending.readBytes())
        assertNull("a file belongs to its name", vault.read("login"))
        for (wrong in listOf(right.copyOf().also { it[20] = (it[20] + 1).toByte() }, right.copyOf(5), ByteArray(0))) {
            login.writeBytes(wrong)
            assertNull(vault.read("login"))
        }
        login.writeBytes(right)
        assertEquals("one", vault.read("login"))
        KeyStore.getInstance("AndroidKeyStore").apply { load(null) }.deleteEntry("dav-connect-vault")
        assertNull("without the key it is worthless", vault.read("login"))
        vault.write("login", "new")
        assertEquals("new", vault.read("login"))
    }
}
