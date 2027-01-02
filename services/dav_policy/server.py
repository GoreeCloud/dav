# SPDX-License-Identifier: GPL-3.0-or-later
"""Run DAV as one program: python -m services.dav_policy.server SETTINGS

Waitress speaks HTTP. It collects a whole request before a worker gets it, so
a slow phone or a slow attacker does not hold one up. DAV listens only on this
computer. A web server in front of it, such as Caddy, brings HTTPS and the
network; without HTTPS a device password would be readable on the way.

SETTINGS is a TOML file:

    data = "/var/lib/goreecloud-dav"        # made by the admin tool, private
    key_file = "/etc/goreecloud-dav/journal.key"
    listen = "127.0.0.1:8790"               # or "unix:/run/goreecloud-dav/dav.sock"

    [identity]                              # leave out to have no device page
    issuer = "https://id.example.org/realms/family"
    client_key_file = "/etc/goreecloud-dav/dav-api.key"
    apps = ["dav-admin", "dav-connect-android"]
    address = "https://dav.example.org"     # tells apps where to sign in; may be left out
    administrators = ["anna"]               # who may use DAV Admin; may be left out, then nobody may
    page_key_file = "/etc/goreecloud-dav/dav-admin.key"  # shows the pages of DAV Admin; needs both lines above

    [history]                    # may be left out
    days = 365                   # how long old versions are kept

Development only. Do not use it for real data yet.
"""
import fcntl
import ipaddress
import logging
import os
from pathlib import Path
import signal
import stat
import sys
import tomllib
from urllib.parse import urlsplit

import waitress

from .access import configuration
from .admin_api import APP, SCOPE as ADMIN_SCOPE, AdminApi
from .admin_page import BACK, AdminPage
from .device_api import SCOPE, DeviceApi, People
from .device_keys import _NAME, DeviceKeys
from .encrypted_recovery import FixturePayloadCodec
from .engine import DavEngine
from .family_spaces import FamilyPolicyStore
from .identity_tokens import ClientKey, IdentityVerifier
from .kept_versions import KeptVersions
from .management import Management
from .policy_gate import FixturePolicyGate
from .recovery import MAX_PAYLOAD, RecoveryJournal
from .sign_in import SignIn
from .whose import Names, Whose
from .write_fence import WriteFence

LIMITS = dict(
    threads=8, connection_limit=200, channel_timeout=60, cleanup_interval=10,
    max_request_header_size=32 * 1024, max_request_body_size=4 * 1024 * 1024,
    # Spill to a file early, so that many large requests do not fill the memory.
    inbuf_overflow=512 * 1024, outbuf_overflow=1024 * 1024)


class BadSettings(Exception):
    pass


class PrivateLog(logging.Handler):
    """Our own messages as they are, and from everyone else only the place.

    The engine writes names of people, calendars and items into its messages,
    and an error can quote what is in them.
    """

    def emit(self, record):
        ours = record.name.startswith("goreecloud.")
        text = record.getMessage() if ours else f"{record.module}, line {record.lineno}"
        print(f"{record.levelname} {record.name}: {text}", file=sys.stderr, flush=True)


def use_private_log():
    logging.basicConfig(level=logging.WARNING, handlers=[PrivateLog()])
    # Radicale brings a handler of its own.
    logging.getLogger("radicale").handlers.clear()
    logging.getLogger("radicale").propagate = True


def read_settings(path):
    """Read and check the file. Anything unknown is refused, not ignored."""
    try:
        with open(path, "rb") as file:
            given = tomllib.load(file)
    except (OSError, tomllib.TOMLDecodeError) as problem:
        raise BadSettings(f"cannot read the settings: {problem}") from None

    def take(table, where, **kinds):
        for name in table.keys() - kinds.keys():
            raise BadSettings(f"unknown setting: {where}{name}")
        for name, kind in kinds.items():
            if type(table.get(name)) is not kind or not table[name]:
                raise BadSettings(f"missing or wrong setting: {where}{name}")
    identity, history = given.pop("identity", None), given.pop("history", {"days": 365})
    take(given, "", data=str, key_file=str, listen=str)
    if identity is not None:
        if type(identity) is not dict:
            raise BadSettings("missing or wrong setting: identity")
        public, administrators = identity.pop("address", None), identity.pop("administrators", [])
        page_key = identity.pop("page_key_file", None)
        take(identity, "identity.", issuer=str, client_key_file=str, apps=list)
        if public is not None and not _plain_address(public):
            raise BadSettings("identity.address must be https:// and a name, without a path")
        if type(administrators) is not list or any(type(a) is not str or not _NAME.fullmatch(a) for a in administrators):
            raise BadSettings("identity.administrators must be names of accounts in DAV")
        if administrators and APP not in identity["apps"]:
            raise BadSettings(f'identity.administrators needs "{APP}" in identity.apps')
        if page_key is not None and (type(page_key) is not str or not page_key or public is None or not administrators):
            raise BadSettings("identity.page_key_file must be a file, and needs identity.address and identity.administrators")
        if page_key is not None and page_key == identity["client_key_file"]:
            raise BadSettings("identity.page_key_file must be a key of its own")
        identity |= {"address": public, "administrators": administrators, "page_key_file": page_key}
    if type(history) is not dict:
        raise BadSettings("missing or wrong setting: history")
    take(history, "history.", days=int)
    if not 1 <= history["days"] <= 3660:
        raise BadSettings("history.days must be 1 to 3660")
    for name in ("data", "key_file"):
        if not Path(given[name]).is_absolute():
            raise BadSettings(f"needs a full path: {name}")
    return given | {"identity": identity, "history": history}


def _plain_address(text):
    try:
        at = urlsplit(text)
        return at.scheme == "https" and at.hostname and at.port != 0 and text == f"https://{at.netloc}" == text.lower() and "@" not in text
    except (AttributeError, TypeError, ValueError):
        return False


def about(identity):
    """What an app needs to know to let a person sign in (RFC 9728)."""
    if identity["address"] is None:
        return None
    return {"resource": identity["address"], "authorization_servers": [identity["issuer"]], "scopes_supported": [SCOPE],
            "bearer_methods_supported": ["header"], "resource_name": "GoreeCloud DAV"}


def address(listen):
    """Only this computer: a socket file, or a loopback address with a port."""
    if listen.startswith("unix:/"):
        # The web server in front needs the same group to reach it.
        return {"unix_socket": listen[5:], "unix_socket_perms": "660"}
    host, _, port = listen.rpartition(":")
    try:
        if not ipaddress.ip_address(host.strip("[]")).is_loopback or not 0 <= int(port) < 65536:
            raise ValueError
    except ValueError:
        raise BadSettings("listen must be a loopback address with a port, or unix:/path") from None
    return {"listen": listen}


def read_key(path):
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        with open(fd, "rb") as file:
            info = os.fstat(fd)
            raw = file.read(33)
    except OSError:
        raise BadSettings("cannot read the key file") from None
    if not stat.S_ISREG(info.st_mode) or info.st_mode & 0o077 or info.st_uid != os.getuid() or len(raw) != 32:
        raise BadSettings("the key file must hold 32 bytes that only this user can read")
    return raw


class Site:
    """Everything that works on one data folder."""

    def __init__(self, settings):
        data = Path(settings["data"])
        if not (data / "history").is_dir():
            raise BadSettings("the data folder is not prepared; use the admin tool first")
        self.data = data
        self.journal = RecoveryJournal(data / "history" / "journal.sqlite",
                                       codec=FixturePayloadCodec(read_key(settings["key_file"])))
        self.policies = FamilyPolicyStore(self.journal)
        self.keys, self.people = DeviceKeys(self.journal), People(self.journal)
        self.history = KeptVersions(self.journal, days=settings["history"]["days"])
        self.names, gate = Names(self.journal), FixturePolicyGate(self.policies)
        self.whose = Whose(gate, self.keys, self.names, self.history)
        engine_settings = configuration(data / "store", self.keys, gate, self.history)
        # The history could not keep a larger item.
        engine_settings.update({"server": {"max_resource_size": str(MAX_PAYLOAD)}}, "GoreeCloud DAV")
        self.engine = DavEngine(engine_settings)


def behind_https(app):
    """Tell the engine the address that people use: that of the web server in front.

    Without the port an item could not be moved, and without the word "https"
    the engine's profile for Apple devices would ask for no encryption.

    Also give it the path as text. The web server hands over each byte as one
    character, and the engine would take the two bytes of an "é" for two.
    """
    def call(environ, start_response):
        try:
            environ["PATH_INFO"] = environ.get("PATH_INFO", "").encode("latin-1").decode("utf-8")
        except UnicodeDecodeError:
            start_response("400 Bad Request", [("Content-Length", "0")])
            return [b""]
        environ.pop("HTTP_X_SCRIPT_NAME", None)
        environ["SERVER_PORT"] = "443"
        environ["HTTP_X_FORWARDED_PROTO"] = "https"
        return app(environ, start_response)
    return call


def serve(settings, *, ready=lambda server: None):
    where, site = address(settings["listen"]), Site(settings)
    log = logging.getLogger("goreecloud.dav")
    lock = os.open(site.data / "server.lock", os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        os.close(lock)
        raise BadSettings("another DAV server already uses this data folder") from None
    fence = WriteFence(site.engine, site.journal)
    try:
        site.history.end_old()
        verifier = notice = None
        if settings["identity"]:
            identity = settings["identity"]
            verifier = IdentityVerifier(issuer=identity["issuer"], audience="dav-api", clients=identity["apps"],
                                        key=ClientKey.load(identity["client_key_file"]))
            notice = about(identity)
        app = DeviceApi(fence, site.keys, site.people, verifier, about=notice, whose=site.whose,
                        doorbell=bool(settings["identity"] and settings["identity"]["administrators"]), log=lambda word: log.warning("device page: %s", word))
        if settings["identity"] and settings["identity"]["administrators"]:
            app = AdminApi(app, Management(site), site.people, verifier, settings["identity"]["administrators"],
                           log=lambda word: log.warning("management: %s", word))
            if settings["identity"]["page_key_file"]:
                sign_in = SignIn(verifier, ClientKey.load(settings["identity"]["page_key_file"]), APP, ADMIN_SCOPE, settings["identity"]["address"] + BACK)
                app = AdminPage(app, sign_in, verifier, site.people, settings["identity"]["administrators"], settings["identity"]["address"],
                                log=lambda word: log.warning("admin page: %s", word))
        server = waitress.create_server(behind_https(app), **LIMITS, **where, url_scheme="https", ident=None, expose_tracebacks=False,
                                        clear_untrusted_proxy_headers=True)
        ready(server)
        # Waitress finishes the requests that workers already have.
        server.run()
    finally:
        fence.close()
        os.close(lock)


def main(arguments):
    if len(arguments) != 1:
        print("usage: python -m services.dav_policy.server SETTINGS", file=sys.stderr)
        return 2
    use_private_log()
    os.umask(0o077)
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))
    try:
        serve(read_settings(arguments[0]), ready=lambda _: print("ready", flush=True))
    except (BadSettings, ValueError) as problem:
        print(f"DAV cannot start: {problem}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
