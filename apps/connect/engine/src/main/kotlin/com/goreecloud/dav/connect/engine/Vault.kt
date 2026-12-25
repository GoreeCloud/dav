// SPDX-License-Identifier: GPL-3.0-only
package com.goreecloud.dav.connect.engine

import android.content.Context
import android.security.keystore.KeyGenParameterSpec
import android.security.keystore.KeyProperties
import android.util.AtomicFile
import java.io.File
import java.io.FileNotFoundException
import java.security.GeneralSecurityException
import java.security.KeyStore
import javax.crypto.Cipher
import javax.crypto.KeyGenerator
import javax.crypto.SecretKey
import javax.crypto.spec.GCMParameterSpec

/**
 * Keeps small secrets in files that only this app can read, encrypted with a key that never leaves the
 * phone's own key store. They are not part of a backup.
 */
class Vault(context: Context) : Secrets {
    private val folder = File(context.noBackupFilesDir, "vault")

    /** Null when there is none, or when it can no longer be opened, such as after the key store was reset. */
    @Synchronized
    override fun read(name: String): String? = try {
        val stored = file(name).readFully()
        val cipher = Cipher.getInstance(CIPHER)
        cipher.init(Cipher.DECRYPT_MODE, key(), GCMParameterSpec(128, stored, 0, IV))
        cipher.updateAAD(name.toByteArray())
        String(cipher.doFinal(stored, IV, stored.size - IV))
    } catch (_: FileNotFoundException) {
        null
    } catch (_: GeneralSecurityException) {
        null
    } catch (_: IllegalArgumentException) {
        null
    }

    @Synchronized
    override fun write(name: String, secret: String?) {
        val file = file(name)
        if (secret == null)
            return file.delete()
        val cipher = Cipher.getInstance(CIPHER)
        cipher.init(Cipher.ENCRYPT_MODE, key())     // the key store picks a new start value each time
        cipher.updateAAD(name.toByteArray())
        val stored = cipher.iv + cipher.doFinal(secret.toByteArray())
        folder.mkdirs()
        val out = file.startWrite()
        try {
            out.write(stored)
            file.finishWrite(out)
        } catch (e: Exception) {
            file.failWrite(out)
            throw e
        }
    }

    private fun file(name: String): AtomicFile {
        require(name.all { it in 'a'..'z' || it == '-' }) { "not a plain name" }
        return AtomicFile(File(folder, name))
    }

    private fun key(): SecretKey {
        val store = KeyStore.getInstance(STORE).apply { load(null) }
        (store.getKey(ALIAS, null) as? SecretKey)?.let { return it }
        return KeyGenerator.getInstance(KeyProperties.KEY_ALGORITHM_AES, STORE).run {
            init(KeyGenParameterSpec.Builder(ALIAS, KeyProperties.PURPOSE_ENCRYPT or KeyProperties.PURPOSE_DECRYPT)
                .setBlockModes(KeyProperties.BLOCK_MODE_GCM).setEncryptionPaddings(KeyProperties.ENCRYPTION_PADDING_NONE).setKeySize(256).build())
            generateKey()
        }
    }

    private companion object {
        const val STORE = "AndroidKeyStore"
        const val ALIAS = "dav-connect-vault"
        const val CIPHER = "AES/GCM/NoPadding"
        const val IV = 12
    }
}
