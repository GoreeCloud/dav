// SPDX-License-Identifier: GPL-3.0-only
package com.goreecloud.dav.connect.engine

import android.accounts.AbstractAccountAuthenticator
import android.accounts.Account
import android.accounts.AccountAuthenticatorResponse
import android.app.Service
import android.content.Intent
import android.os.Bundle

/** Android deletes the events and contacts of accounts that no app stands behind. So the tests have a kind of account. */
class TestAccounts : Service() {
    override fun onBind(intent: Intent?) = object : AbstractAccountAuthenticator(this) {
        override fun addAccount(r: AccountAuthenticatorResponse?, type: String?, token: String?, features: Array<String>?, o: Bundle?) = null
        override fun editProperties(r: AccountAuthenticatorResponse?, type: String?) = null
        override fun getAuthTokenLabel(token: String?) = null
        override fun confirmCredentials(r: AccountAuthenticatorResponse?, a: Account?, o: Bundle?) = null
        override fun updateCredentials(r: AccountAuthenticatorResponse?, a: Account?, token: String?, o: Bundle?) = null
        override fun getAuthToken(r: AccountAuthenticatorResponse?, a: Account?, token: String?, o: Bundle?) = null
        override fun hasFeatures(r: AccountAuthenticatorResponse?, a: Account?, features: Array<out String>?) = null
    }.iBinder
}
