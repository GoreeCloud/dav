// SPDX-License-Identifier: GPL-3.0-only
package com.goreecloud.dav.connect.ui

import androidx.compose.foundation.BorderStroke
import androidx.compose.foundation.Canvas
import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.ColumnScope
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.widthIn
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.selection.selectableGroup
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.graphics.drawscope.Stroke
import androidx.compose.ui.graphics.drawscope.scale
import androidx.compose.ui.graphics.vector.PathParser
import androidx.compose.ui.semantics.LiveRegionMode
import androidx.compose.ui.semantics.clearAndSetSemantics
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.liveRegion
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import com.goreecloud.dav.connect.engine.DeviceLogin
import java.time.ZoneId
import java.time.format.DateTimeFormatter

/** A page with room for the status bar above and the floating bar below. */
@Composable
fun Page(around: PaddingValues, title: String, onBack: (() -> Unit)? = null, body: @Composable ColumnScope.() -> Unit) =
    Column(Modifier.fillMaxSize().background(look.page).verticalScroll(rememberScrollState()).padding(around), horizontalAlignment = Alignment.CenterHorizontally) {
        Column(Modifier.widthIn(max = 600.dp).fillMaxWidth().padding(24.dp, if (onBack == null) 20.dp else 4.dp, 24.dp, 20.dp)) {
            if (onBack != null) BackButton(onBack)
            Heading(title, Modifier.padding(top = if (onBack == null) 0.dp else 6.dp), 32, 38)
            body()
        }
    }

private val print = listOf(
    "M46.7 146.7A78 78 0 1 1 193.3 146.7", "M68.6 178.7A78 78 0 0 0 171.4 178.7", "M38.6 73A94 94 0 0 1 201.4 73", "M210.4 94.1A94 94 0 0 1 157 206.3",
    "M83 206.3A94 94 0 0 1 29.6 94.1", "M65 24.7A110 110 0 0 1 175 24.7", "M203.5 48.2A110 110 0 0 1 224.7 154.5", "M15.3 154.5A110 110 0 0 1 36.5 48.2"
).map { PathParser().parsePathString(it).toPath() }

/** The letters that stand in for a photo, inside the lines that every GoreeCloud profile has. */
@Composable
private fun Portrait(letters: String) {
    val lines = if (look.page.red > 0.5f) look.brand else look.ring
    Box(Modifier.size(108.dp).clearAndSetSemantics { contentDescription = "No photo yet. The letters $letters stand in" }, Alignment.Center) {
        Canvas(Modifier.fillMaxSize()) { scale(size.width / 240f, Offset.Zero) { for (line in print) drawPath(line, lines, style = Stroke(9f)) } }
        Box(Modifier.size(56.dp).background(look.tint, CircleShape), Alignment.Center) { Text(letters, color = look.text, fontSize = 22.sp, fontWeight = FontWeight.Bold) }
    }
}

fun lettersOf(name: String): String = name.split(' ', '.', '-', '_').filter { it.isNotBlank() }.let { parts ->
    (if (parts.size > 1) "${parts.first().first()}${parts.last().first()}" else name.take(1)).uppercase()
}

enum class Inside { TIMING, AI, SCREENSHOTS, SUPPORT, REPORT, HELP, ABOUT }

class SettingsWords(val timing: String, val ai: String, val screenshots: String)

@Composable
fun SettingsScreen(
    login: DeviceLogin, words: SettingsWords, glass: Boolean, glassPossible: Boolean, onGlass: (Boolean) -> Unit, around: PaddingValues,
    onOpen: (Inside) -> Unit, onAccount: () -> Unit, onSignOut: () -> Unit
) = Page(around, "Settings") {
    var told by rememberSaveable { mutableStateOf<String?>(null) }
    Section("Profile")
    val full = login.fullName ?: login.user.replaceFirstChar(Char::uppercase)
    Row(Modifier.padding(top = 4.dp, bottom = 12.dp), Arrangement.spacedBy(16.dp), Alignment.CenterVertically) {
        Portrait(lettersOf(full))
        Column(Modifier.weight(1f)) {
            Words(full, 21, 27, weight = FontWeight.Bold)
            Words(login.user, 15, 21, color = look.soft)
            LinkButton("Add a photo", { told = "photo" })
            if (told == "photo") Later("A photo")
        }
    }
    val known = login.issuer != null
    @Composable
    fun fact(name: String, value: String, action: String, last: Boolean = false, onClick: () -> Unit) = Column {
        Line(value, "", last = last || told == name, min = 66.dp, above = name) { LinkButton(action, onClick, describe = "$action $name") }
        if (told == name) Later(name)
    }
    val account: (String) -> () -> Unit = { name -> { if (known) onAccount() else told = name } }
    fact("Name", login.fullName ?: "Not known here", "Change", onClick = account("Name"))
    fact("Bio", "Nothing yet", "Write") { told = "Bio" }
    fact("Username", login.user, "Change", onClick = account("Username"))
    fact("Email address", login.email ?: "Not known here", "Change", onClick = account("Email address"))
    fact("Password", "At GoreeCloud Identity", "Change", last = true, onClick = account("Password"))
    Words(
        if (known) "You change your profile at GoreeCloud Identity, for every GoreeCloud app at once. The person who runs this server sees when your name, username, email address or password changes, but never the password."
        else "You signed in with a device password, so this app knows only your username. Sign in with GoreeCloud to see your profile here.", 14, 21, Modifier.padding(top = 12.dp), look.soft)
    Section("This phone")
    val until = DateTimeFormatter.ofPattern("MMMM yyyy").format(login.until.atZone(ZoneId.systemDefault()))
    Line("Signed in at ${login.server.removePrefix("https://")}", "With its own password, until $until", min = 66.dp)
    Line("When to sync", words.timing, last = true, min = 66.dp, onClick = { onOpen(Inside.TIMING) }) { Go() }
    Section("More")
    Line("AI", words.ai, min = 66.dp, onClick = { onOpen(Inside.AI) }) { Go() }
    Line("Screenshots", words.screenshots, min = 66.dp, onClick = { onOpen(Inside.SCREENSHOTS) }) { Go() }
    SwitchLine("Frosted glass", if (glassPossible) "For the bar at the bottom" else "Needs Android 12 or later", glass && glassPossible, onGlass, min = 66.dp, enabled = glassPossible)
    Line("Support", "Report a problem, help, setup and tips", last = true, min = 66.dp, onClick = { onOpen(Inside.SUPPORT) }) { Go() }
    OutlinedButton(onSignOut, Modifier.padding(top = 18.dp).fillMaxWidth().heightIn(min = 54.dp), shape = RoundedCornerShape(18.dp), border = BorderStroke(1.5.dp, look.line)) {
        Text("Sign out of this phone", color = look.brand, fontSize = 16.sp, fontWeight = FontWeight.SemiBold)
    }
}

/** Honest about what is not there yet. */
@Composable
private fun Later(what: String) = Words(
    if (what == "Bio" || what == "A photo") "GoreeCloud Identity does not keep ${if (what == "Bio") "a bio" else "photos"} yet. As soon as it does, you can change this here, for every app at once."
    else "This is kept at GoreeCloud Identity. Sign in with GoreeCloud on this phone to change it.",
    14, 20, Modifier.padding(vertical = 8.dp).semantics { liveRegion = LiveRegionMode.Polite }, look.warning)

/** How often to look, and what the app calls it. */
val rhythms = listOf(15 to "Every 15 minutes", 60 to "Every hour", 360 to "Every 6 hours", 1440 to "Once a day", 0 to "Only when I tap the ring")

fun rhythm(minutes: Int) = rhythms.firstOrNull { it.first == minutes }?.second ?: "Every $minutes minutes"
fun timingWords(rightAway: Boolean, minutes: Int): String {
    val often = rhythm(minutes).replaceFirstChar(Char::lowercase)
    return if (minutes == 0) if (rightAway) "When something changes here" else "Only when you tap the ring"
    else if (rightAway) "When something changes, and $often" else rhythm(minutes)
}

@Composable
fun TimingScreen(rightAway: Boolean, onRightAway: (Boolean) -> Unit, minutes: Int, onMinutes: (Int) -> Unit, awake: Boolean, onAwake: () -> Unit, around: PaddingValues, onBack: () -> Unit) =
    Page(around, "When to sync", onBack) {
        Gap(12)
        SwitchLine("Send changes right away", "So the others see them.", rightAway, onRightAway, min = 70.dp)
        Line("Work while the phone sleeps", "Without this, changes may come late.", last = true, min = 70.dp) { if (awake) Done() else SmallButton("Allow", onAwake) }
        Section("Look for what the others changed")
        Column(Modifier.selectableGroup()) {
            rhythms.forEachIndexed { i, (often, name) -> ChoiceLine(name, if (often == 15) "Uses a little more battery" else "", minutes == often, { onMinutes(often) }, i == rhythms.lastIndex) }
        }
        Words("Android chooses the exact moment, to save battery.", 14, 20, Modifier.padding(top = 10.dp), look.soft)
    }

@Composable
fun SupportScreen(around: PaddingValues, onBack: () -> Unit, onTips: () -> Unit, onSetup: () -> Unit, onOpen: (Inside) -> Unit, onSecurity: () -> Unit, version: String) = Page(around, "Support", onBack) {
    Section("Getting to know the app")
    Line("Show the tips again", "Three short ones, on the real screens", min = 72.dp) { SmallButton("Show", onTips, Modifier.semantics { contentDescription = "Show the tips again" }) }
    Line("Go through setup again", "Keeps everything that is already here", last = true, min = 68.dp, onClick = onSetup) { Go() }
    Section("Help")
    Line("Report a problem", "You see everything before it is sent", min = 68.dp, onClick = { onOpen(Inside.REPORT) }) { Go() }
    Line("Help and questions", "Also works without a connection", min = 68.dp, onClick = { onOpen(Inside.HELP) }) { Go() }
    Line("Report a security problem", "In private, not on the public page", last = true, min = 68.dp, onClick = onSecurity) { Go() }
    Section("About")
    Line("DAV Connect", "Version $version, source code and licenses", last = true, min = 68.dp, onClick = { onOpen(Inside.ABOUT) }) { Go() }
}

/** The text of a report. Only what the person typed and, if they want, these few facts. */
fun reportOf(what: String, steps: String, wanted: String, facts: String?): String = buildString {
    append("**What happened**\n").append(what.trim()).append("\n\n")
    if (steps.isNotBlank()) append("**What I did before**\n").append(steps.trim()).append("\n\n")
    if (wanted.isNotBlank()) append("**What I expected**\n").append(wanted.trim()).append("\n\n")
    if (facts != null) append("**About the app**\n").append(facts).append("\n")
}.trim()

@Composable
fun ReportScreen(facts: String, around: PaddingValues, onBack: () -> Unit, onSend: (String, String) -> Unit, onCopy: (String) -> Unit) = Page(around, "Report a problem", onBack) {
    var title by rememberSaveable { mutableStateOf("") }
    var what by rememberSaveable { mutableStateOf("") }
    var steps by rememberSaveable { mutableStateOf("") }
    var wanted by rememberSaveable { mutableStateOf("") }
    var include by rememberSaveable { mutableStateOf(true) }
    Softly("Reports are public on GitHub. Leave out names, addresses and passwords.", Modifier.padding(top = 10.dp, bottom = 18.dp))
    Field("In a few words", title, { title = it })
    Gap(18)
    Field("What happened?", what, { what = it }, lines = 3)
    Gap(18)
    Field("What did you do before? (optional)", steps, { steps = it }, lines = 2)
    Gap(18)
    Field("What did you expect? (optional)", wanted, { wanted = it }, lines = 2)
    Gap(8)
    SwitchLine("Add facts about the app", "Version, Android and phone model. Nothing about your calendar or contacts.", include, { include = it }, last = true, min = 78.dp)
    Section("This is what gets sent")
    val text = reportOf(what.ifBlank { "…" }, steps, wanted, facts.takeIf { include })
    Words(text, 15, 22, Modifier.fillMaxWidth().padding(top = 6.dp).background(look.panel, RoundedCornerShape(18.dp)).padding(16.dp))
    Gap(18)
    MainButton("Continue on GitHub", { onSend(title.trim(), text) }, enabled = title.isNotBlank() && what.isNotBlank())
    QuietButton("Copy the text", { onCopy(text) })
    Words("GitHub opens in your browser with this text. Nothing is sent before you tap Create there. You need a GitHub account.", 14, 20, Modifier.padding(top = 6.dp), look.soft)
}

private val answers = listOf(
    "Where do I see my events and contacts?" to "In the calendar and contacts apps that you already use. DAV Connect keeps them in sync, it does not show them itself.",
    "Something I changed is not on the other phone" to "Look at the main screen first. It says whether all is well. Tap the ring to sync now, then do the same on the other phone. If you can only look at a calendar, your changes to it stay on this phone and the app tells you.",
    "What happens without a connection?" to "Everything stays usable. What you change waits on this phone and goes out as soon as there is a connection.",
    "Two of us changed the same event" to "Nothing is lost. The app asks you which version is right, and you can also keep both. The other one stays in the history for a year.",
    "I switched a calendar off by mistake" to "Switch it on again. It comes back from your server as it was.",
    "Changes come late" to "Open Settings, then When to sync, and allow work while the phone sleeps. Some phones stop apps early to save battery.",
    "I lost my phone" to "Ask the person who runs your server to remove that device. Its password then opens nothing any more. Your other devices are not affected.",
    "What does the app send, and to whom?" to "Only your calendars and contacts, and only to your own server, encrypted on the way. There is no tracking and no advertising.")

@Composable
fun HelpScreen(around: PaddingValues, onBack: () -> Unit) = Page(around, "Help and questions", onBack) {
    for ((question, answer) in answers) {
        Words(question, 18, 24, Modifier.padding(top = 24.dp), weight = FontWeight.SemiBold)
        Softly(answer, Modifier.padding(top = 6.dp))
    }
}

private val parts = listOf(
    "DAVx5 (synctools and parts of its core)" to "GPL-3.0-only", "GoreeCloud UI and GoreeCloud Notify" to "MIT", "dav4jvm" to "MPL-2.0", "Kotlin, Ktor and OkHttp" to "Apache-2.0",
    "Android Jetpack and Compose" to "Apache-2.0", "Nimbus OAuth 2.0 SDK and JOSE + JWT" to "Apache-2.0", "ical4j" to "BSD-3-Clause", "ez-vcard" to "BSD-2-Clause", "Guava" to "Apache-2.0")

@Composable
fun AboutScreen(version: String, around: PaddingValues, onBack: () -> Unit, onSource: () -> Unit) = Page(around, "DAV Connect", onBack) {
    RingArt(140.dp, look.page, Modifier.padding(vertical = 16.dp).align(Alignment.CenterHorizontally))
    Line("Version", version)
    Line("Source code", "On GitHub, open to everyone", last = true, onClick = onSource) { Go() }
    Section("License")
    Softly("DAV Connect is free software under the GNU General Public License, version 3. You may use, study, share and change it. It comes without any warranty.")
    Section("Made with")
    parts.forEachIndexed { i, (name, license) -> Line(name, license, last = i == parts.lastIndex, min = 56.dp) }
}
