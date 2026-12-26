# SPDX-License-Identifier: GPL-3.0-or-later
"""Break one safeguard of DAV Connect at a time and check that a test notices.

Usage: sabotage_connect.py <python with DAV> [part/of]     part/of: only every of-th case, such as 1/3

Changes the files of the engine and puts them back, so use a copy or CI. Needs imports/davx5/prepare.sh.
"""
from pathlib import Path
import shutil
import subprocess
import sys
from xml.etree import ElementTree

CLIENT = Path(__file__).resolve().parent
CONNECT = CLIENT.parents[1] / "apps/connect"
CODE = CONNECT / "engine/src/main/kotlin/com/goreecloud/dav/connect/engine"
RESULTS = CONNECT / "engine/build/test-results/testDebugUnitTest"
SYNC, KEEP, TEXT, SERVER, SIGN, APP, PLACES, WHOSE = "CollectionSync", "Conflicts", "Text", "Server", "SignIn", "Connect", "Places", "Whose"
# Name of what is taken away: (file, code, broken code).
CASES = {
    "a change is sent whatever version is there": (
        SYNC, "remote.updateMember(name, out.content, item.eTag.takeIf { item.scheduleTag == null }, item.scheduleTag)",
        "remote.updateMember(name, out.content)"),
    "a deletion is sent whatever version is there": (
        SYNC, "remote.deleteMember(name, item.eTag.takeIf { item.scheduleTag == null }, item.scheduleTag)", "remote.deleteMember(name)"),
    "a change of an unknown version is sent": (SYNC, "                    !item.hasVersion() -> null\n", ""),
    "a deletion of an unknown version is sent": (SYNC, "if (!item.hasVersion())", "if (false)"),
    "a conflict is not kept": (
        SYNC, "        conflicts.notice(Conflict(address", "        if (false) conflicts.notice(Conflict(address"),
    "our own upload counts as a conflict": (
        SYNC, "theirs != null && sameContent(out.text, theirs.content) ->", "theirs != null && name.isEmpty() ->"),
    "a conflict replaces what is being written": (SYNC, "            items.changedSince(item, out) -> Unit\n", ""),
    "a download replaces what is being written": (SYNC, "item != null && items.changedHere(item)", "false"),
    "a deletion there replaces what is being written": (SYNC, "item != null && !items.changedHere(item)", "item != null"),
    "one refused change ends the sync": (SYNC, "                    e.statusCode in REFUSED -> ", "                    false -> "),
    "one unreadable item ends the sync": (SYNC, "        } catch (_: UnreadableItem) {", "        } catch (_: ArithmeticException) {"),
    "a reader's words go to the server": (SYNC, "if (local.readOnly)", "if (false)"),
    "a reader's words are dropped": (
        SYNC, "            notice(Conflict.Kind.NOT_ALLOWED, item.fileName ?: out.fileName, out.text, null)\n", ""),
    "what is gone there stays here after a full list": (SYNC, "                local.removeNotDirtyMarked(0)\n", ""),
    "a full list does not start from nothing": (
        SYNC, "                complete = true\n                local.markNotDirty(0)\n", "                complete = true\n"),
    "an old bookmark is not noticed": (SYNC, "if (known == null || !e.errors.contains(Error(WebDAV.ValidSyncToken)))", "if (true)"),
    "after a break in a full list the rest is forgotten": (SYNC, "known == null || known.initialSync == true", "known == null"),
    "a list without end is followed": (SYNC, "state != null && !(more && state == known?.value)", "state != null"),
    "what was seen is not remembered": (SYNC, "            local.lastSyncState = known\n", ""),
    "a deletion that was already done ends the sync": (SYNC, "                    in GONE -> item.deleteLocal()\n", ""),
    "my decision overwrites whatever is there": (
        KEEP, "remote.updateMember(name, content(name, mine), ifETag = conflict.theirETag)", "remote.updateMember(name, content(name, mine))"),
    "an unseen version is not shown": (KEEP, "            update(conflict.copy(theirs = now?.content, theirETag = now?.eTag, who = who(name)))\n", ""),
    "a decision whose answer got lost is asked again": (KEEP, "!sameContent(mine, now.content)", "true"),
    "both versions are the same event": (KEEP, "withNewUid(mine!!, uid)", "mine!!"),
    "trying again makes a third event": (
        KEEP, 'UUID.nameUUIDFromBytes("${conflict.collection}\\n$name\\n${conflict.id}\\n$mine".toByteArray())', "UUID.randomUUID()"),
    "a reader may push": (KEEP, "choice == Choice.THEIRS || conflict.kind != Conflict.Kind.NOT_ALLOWED", "true"),
    "the same conflict is asked twice": (KEEP, "db.delete(", "if (false) db.delete("),
    "a reader's words replace each other": (KEEP, " AND kind!=?", " AND kind IS NOT ?||'x'"),
    "a conflict is settled twice": (KEEP, "id=? AND settled IS NULL", "id=?"),
    "settled conflicts end early": (KEEP, "Duration.ofDays(365)", "Duration.ofDays(364)"),
    "a different text counts as the same": (TEXT, "facts(one) == facts(other)", "true"),
    "a line may move to another alarm": (TEXT, 'open.last().facts += "$it" }\n            in STAMPS', "open.last().facts += it.facts }\n            in STAMPS"),
    "the password goes to other servers": (SERVER, "if (server.sameServer(request.url.build()))", "if (true)"),
    "the password goes out without HTTPS": (SERVER, "server.protocol == URLProtocol.HTTPS ||", "true ||"),
    "a server sends people to the Identity of another one": (SIGN, 'about.optString("resource") != server || ', ""),
    "people sign in without HTTPS": (SIGN, "serverAddress(place, allowLocalHttp) != place || ", ""),
    "the sign-in goes to an address of someone else": (SIGN, 'it.startsWith("$issuer/") && ', ""),
    "any app can finish a sign-in": (SIGN, "response.state == null || response.state != State(pending.state)", "false"),
    "an old sign-in still works": (SIGN, "now() - pending.started !in 0..LIFETIME_MS", "false"),
    "the answer of another Identity counts": (SIGN, "response.issuer != null && response.issuer.value != pending.identity.issuer", "false"),
    "nobody checks who signed in": (
        SIGN, "        val person = IDTokenValidator(Issuer(pending.identity.issuer), CLIENT, JWSAlgorithm.RS256, JWKSet.parse(keys.toString()))\n"
              "            .validate(granted.idToken, Nonce(pending.nonce))\n",
        "        val person = com.nimbusds.openid.connect.sdk.claims.IDTokenClaimsSet(granted.idToken.jwtClaimsSet)\n"),
    "the sign-in stays open": (SIGN, "refresh ?: access", 'com.nimbusds.oauth2.sdk.token.BearerAccessToken("x")'),
    "the password shows up in reports": (SIGN, 'toString() = "DeviceLogin(redacted)"', 'toString() = "DeviceLogin($password)"'),
    "everything is synced without being chosen": (APP, "some.filter { it.chosen && it.shared }", "some.filter { it.shared }"),
    "what is no longer shared is synced": (APP, "some.filter { it.chosen && it.shared }", "some.filter { it.chosen }"),
    "what is no longer shared can be changed": (APP, "                phone.freeze(gone.there)\n", "                Unit\n"),
    "turning off drops unsent changes": (APP, "!evenUnsent && !allSent(listOf(place))", "false"),
    "signing out drops unsent changes": (APP, "!allSent(chosen) || ", ""),
    "signing out drops conflicts": (APP, " || conflicts.open().isNotEmpty()", ""),
    "a password that still works is not mentioned": (APP, "                return@alone Left.OFFLINE\n", "                Unit\n"),
    "something stays after signing out": (APP, "        conflicts.forget()\n", ""),
    "the login stays after signing out": (APP, "        secrets.write(LOGIN, null)\n", ""),
    "someone else takes over the calendars": (APP, "old.server != new.server || old.user != new.user", "false"),
    "a removed account comes back": (APP, "if (!phone.joined())", "if (false)"),
    "an old password stays usable": (APP, "            quietly { withdraw(old) }\n", "            Unit\n"),
    "one broken calendar stops all": (APP, "if (report.stopped?.why in CONCERNS_ALL)", "if (report.stopped != null)"),
    "calendars are read without permission": (APP, "                if (phone.allowed(there.kind))\n                    phone.with", "                if (true)\n                    phone.with"),
    "two syncs meet": (APP, "one.withLock { withContext(Dispatchers.IO) { block() } }", "withContext(Dispatchers.IO) { block() }"),
    "names go to the phone's log": (APP, '        Logger.getLogger("").level = Level.OFF\n', ""),
    "history never ends": (PLACES, '"at < ?"', '"at < 0*?"'),
    "a new calendar is chosen by itself": (PLACES, "chosen INTEGER NOT NULL DEFAULT 0", "chosen INTEGER NOT NULL DEFAULT 1"),
    "an update of the app loses who it was": (PLACES, "        if (old < 2) {", "        if (false) {"),
    "a conflict does not say who it was": (APP, ", conflicts, who(http, there)) {", ", conflicts) {"),
    "after another change the wrong person is named": (KEEP, ", who = who(name)))", "))"),
    "this phone is named as the other one": (WHOSE, "if (device == me) null else", "if (false) null else"),
    "signing out leaves the password usable": (SIGN, 'own("DELETE", ', 'own("GET", '),
}


def failures(python):
    # First only the compiler: code that does not compile proves nothing.
    done = subprocess.run(["./gradlew", "--quiet", ":engine:compileDebugKotlin"], cwd=CONNECT, capture_output=True, text=True)
    if done.returncode:
        raise SystemExit("it does not compile:\n" + (done.stdout + done.stderr)[-3000:])
    shutil.rmtree(RESULTS, ignore_errors=True)
    done = subprocess.run(
        [sys.executable, str(CLIENT / "for_connect.py"), python, "./gradlew", "--quiet", ":engine:testDebugUnitTest",
         "--tests", "com.goreecloud.*"], cwd=CONNECT, capture_output=True, text=True)
    cases = [case for file in RESULTS.glob("*.xml") for case in ElementTree.parse(file).getroot().iter("testcase")]
    failed = [case.get("name") for case in cases if case.find("failure") is not None or case.find("error") is not None]
    if not cases or bool(done.returncode) != bool(failed):
        raise SystemExit("the tests did not run:\n" + (done.stdout + done.stderr)[-4000:])
    return failed


def main(python, part="1/1"):
    number, of = map(int, part.split("/"))
    failed = failures(python)
    if failed:
        raise SystemExit("\n".join(["tests fail before anything is broken:", *failed]))
    missed = []
    for i, (name, (file, old, new)) in enumerate(CASES.items()):
        path = CODE / f"{file}.kt"
        text = path.read_text()
        if text.count(old) != 1:
            raise SystemExit(f"{name}: the code is there {text.count(old)} times")
        if i % of != number - 1:
            continue
        path.write_text(text.replace(old, new))
        try:
            print("breaking:", name, flush=True)
            failed = failures(python)
        finally:
            path.write_text(text)
        print(f"  noticed by {len(failed)}: {failed[0]}" if failed else "  MISSED", flush=True)
        missed += [name] * (not failed)
    print(f"{len(missed)} missed")
    return bool(missed)


if __name__ == "__main__":
    sys.exit(main(str(Path(sys.argv[1]).absolute()), *sys.argv[2:]))
