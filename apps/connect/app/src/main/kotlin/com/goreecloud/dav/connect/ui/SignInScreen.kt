// SPDX-License-Identifier: GPL-3.0-only
package com.goreecloud.dav.connect.ui

import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.offset
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.statusBarsPadding
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.geometry.CornerRadius
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.geometry.Size
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.drawscope.DrawScope
import androidx.compose.ui.semantics.LiveRegionMode
import androidx.compose.ui.semantics.liveRegion
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.input.ImeAction
import androidx.compose.ui.text.input.KeyboardType
import androidx.compose.ui.text.input.PasswordVisualTransformation
import androidx.compose.ui.unit.dp
import com.goreecloud.dav.connect.SigningIn

/** The little calendar days of the approved drawing. Their places are parts of the width and points from the top. */
fun DrawScope.scatter(color: Color, strength: Float, vararg places: Triple<Float, Int, Float>, size: Int = 24) {
    for ((x, y, alpha) in places)
        drawRoundRect(color.copy(alpha = alpha * strength), Offset(this.size.width * x, y.dp.toPx()), Size(size.dp.toPx(), size.dp.toPx()), CornerRadius((size * 0.29f).dp.toPx()))
}

@Composable
fun SignInScreen(
    state: SigningIn, server: String, onBrowser: (String) -> Unit, onPassword: (String, String, String) -> Unit, onStop: () -> Unit,
    startWithPassword: Boolean = false, secret: @Composable (@Composable () -> Unit) -> Unit = { it() }
) {
    var address by rememberSaveable { mutableStateOf(server) }
    var byPassword by rememberSaveable { mutableStateOf(startWithPassword) }
    var user by rememberSaveable { mutableStateOf("") }
    var word by remember { mutableStateOf("") }     // never kept anywhere but here
    val busy = state is SigningIn.Working || state is SigningIn.InBrowser
    val squares = if (look.page.red > 0.5f) Color.White else Color(0xFFFFD98A)
    val strength = if (look.page.red > 0.5f) 1f else 0.35f
    val send = { if (byPassword) onPassword(address, user, word) else onBrowser(address) }
    val page: @Composable () -> Unit = {
        Sheet(
            top = {
                Hill(if (byPassword) 236.dp else 396.dp, curve = 40.dp, draw = {
                    if (!byPassword) scatter(squares, strength, Triple(.07f, 88, .55f), Triple(.835f, 108, .4f), Triple(.05f, 204, .3f), Triple(.86f, 212, .3f), Triple(.15f, 304, .4f), Triple(.8f, 324, .55f))
                }) {
                    RingArt(if (byPassword) 128.dp else 236.dp, look.hero, Modifier.align(Alignment.Center).statusBarsPadding().offset(y = (-6).dp))
                }
            },
            bottom = {
                if (state == SigningIn.InBrowser) {
                    MainButton("Open the sign-in page again", { onBrowser(address) })
                    QuietButton("Stop signing in", onStop)
                } else {
                    MainButton(if (state == SigningIn.Working) "One moment…" else if (byPassword) "Sign in" else "Continue with GoreeCloud", send,
                        enabled = !busy && address.isNotBlank() && (!byPassword || user.isNotBlank() && word.isNotBlank()))
                    QuietButton(if (byPassword) "Continue with GoreeCloud instead" else "Use a device password instead", { byPassword = !byPassword; word = ""; onStop() })
                }
            }
        ) {
            Heading(if (byPassword) "Sign in with a device password" else "Your calendar and contacts, always with you")
            Softly(
                if (state == SigningIn.InBrowser) "Your browser is open. Sign in there, then you come back here by yourself."
                else if (byPassword) "The person who runs your server can make one for this phone. It is not the password of your account."
                else "From your own DAV server. Nothing passes through anyone else.", Modifier.padding(top = 8.dp))
            Gap(20)
            Field("Address of your DAV server", address, { address = it }, hint = "dav.example.com",
                keyboard = KeyboardOptions(keyboardType = KeyboardType.Uri, imeAction = if (byPassword) ImeAction.Next else ImeAction.Go, autoCorrectEnabled = false), onDone = { if (!byPassword) send() })
            if (byPassword) {
                Gap(18)
                Field("Your name on this server", user, { user = it }, keyboard = KeyboardOptions(autoCorrectEnabled = false, imeAction = ImeAction.Next))
                Gap(18)
                Field("Device password", word, { word = it }, keyboard = KeyboardOptions(keyboardType = KeyboardType.Password, imeAction = ImeAction.Go),
                    hidden = PasswordVisualTransformation(), onDone = send)
            }
            if (state is SigningIn.Failed) Column(Modifier.semantics { liveRegion = LiveRegionMode.Polite }) {
                Words(state.words, 16, 23, Modifier.padding(top = 16.dp), look.warning, FontWeight.Medium)
            }
        }
    }
    if (byPassword) secret(page) else page()
}
