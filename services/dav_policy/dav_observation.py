# SPDX-License-Identifier: GPL-3.0-or-later
"""Read-only observation of the pinned Radicale fixture DAV interface.

Only a trusted in-process fixture transport is qualified. A successful
PROPFIND listing is not proof of completeness; never feed this observation
directly to deletion planning. No network client or production auth here.
"""
from contextlib import closing
from dataclasses import dataclass
from hashlib import sha256
import re
from urllib.parse import unquote

from defusedxml import ElementTree as XML
from defusedxml.common import DefusedXmlException
from xml.etree.ElementTree import ParseError

from .identifiers import validate_identifier
from .recovery import Revision, MAX_COLLECTION_BYTES, MAX_ITEMS, MAX_PAYLOAD

_LIST_REQUEST = '<D:propfind xmlns:D="DAV:"><D:prop><D:resourcetype/><D:getetag/></D:prop></D:propfind>'
_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,127}")
# For accounts and collections. Apps name the items: see _is_item.
_ETAG = re.compile(r'"[0-9a-f]{64}"')
_D = "{DAV:}"
_MAX_XML = 8 * 1024 * 1024


@dataclass(frozen=True)
class Observation:
    account: str
    collection: str
    generation: str
    revisions: tuple[Revision, ...]

    def document(self):
        """Intentionally incomplete; Snapshot.parse must reject this."""
        return dict(account=self.account, collection=self.collection,
                    generation=self.generation, complete=False,
                    resources={r.resource:r.revision for r in self.revisions})


def _is_item(name):
    """A file name that the engine accepts, such as "123@example.com.ics"."""
    try:
        validate_identifier(name)
    except ValueError:
        return False
    return "/" not in name and name[0] != "." and name[-1] != "~" and len(name.encode()) <= 255


def _scope(account, collection):
    if any(type(x) is not str or not _NAME.fullmatch(x)
           for x in (account, collection)):
        raise ValueError("invalid fixture collection")
    return f"/{account}/{collection}/"


def parse_listing(body, path):
    if type(body) is not str or len(body) > _MAX_XML:
        raise ValueError("invalid fixture listing")
    try:
        raw = body.encode("utf-8")
        if len(raw) > _MAX_XML:
            raise ValueError("invalid fixture listing")
        root = XML.fromstring(raw)
    except (ParseError, DefusedXmlException, UnicodeError) as exc:
        raise ValueError("invalid fixture listing") from exc
    if root.tag != _D+"multistatus":
        raise ValueError("invalid fixture listing")
    rows = {}
    generation = None
    for response in root:
        if response.tag != _D+"response":
            raise ValueError("unexpected fixture response")
        hrefs = response.findall(_D+"href")
        stats = response.findall(_D+"propstat")
        if len(hrefs)!=1 or len(stats)!=1 or response.find(_D+"status") is not None:
            raise ValueError("unexpected fixture response")
        try:
            href = unquote(hrefs[0].text or "", errors="strict")
        except UnicodeDecodeError:
            raise ValueError("invalid fixture resource response") from None
        status = stats[0].findtext(_D+"status", "")
        if status.split()[1:2] != ["200"]:
            raise ValueError("incomplete fixture properties")
        props = stats[0].findall(_D+"prop")
        if len(props)!=1:
            raise ValueError("invalid fixture properties")
        tags = props[0].findall(_D+"getetag")
        kinds = props[0].findall(_D+"resourcetype")
        if len(tags)!=1 or len(kinds)!=1 or not _ETAG.fullmatch(tags[0].text or ""):
            raise ValueError("invalid fixture revision")
        etag = tags[0].text
        if href == path:
            if generation is not None or kinds[0].find(_D+"collection") is None:
                raise ValueError("invalid fixture collection response")
            generation = etag
            continue
        name = href.removeprefix(path)
        if (not href.startswith(path) or not _is_item(name)
                or len(kinds[0]) or name in rows or len(rows)>=MAX_ITEMS):
            raise ValueError("invalid fixture resource response")
        rows[name] = etag
    if generation is None:
        raise ValueError("missing fixture collection response")
    return generation, rows


def _known(journal, account, collection, rows):
    """Contents from the journal; capture_observed checks them like an answer."""
    found = {}
    with closing(journal._connect()) as db:
        db.execute("BEGIN")
        for name, etag in rows.items():
            try:
                found[name] = journal._recover_in(db, account, collection, name, etag).decode("utf-8")
            except KeyError:
                pass
    return found


def capture_observed(request, *, account, collection, journal=None):
    """Capture matching observed representations, not an atomic DAV snapshot.

    request is the existing authenticated synthetic fixture transport; its
    expected-status contract must raise on failure. No request is sent to an
    arbitrary URL. Repeated listings detect some changes, not ABA races.

    An ETag is the checksum of the contents. With a journal, contents that it
    already holds under the listed ETag are taken from there instead of being
    read from the server again.
    """
    path = _scope(account, collection)
    def listing():
        _, body = request("PROPFIND", path, _LIST_REQUEST,
                          expected=207, HTTP_DEPTH="1")
        return parse_listing(body, path)
    generation, rows = listing()
    known = {} if journal is None else _known(journal, account, collection, rows)
    revisions = []
    total = 0
    for name, etag in sorted(rows.items()):
        if name in known:
            headers, body = {"ETag": etag}, known.pop(name)
        else:
            headers, body = request("GET", path+name, expected=200)
        if type(body) is not str or len(body)>MAX_PAYLOAD:
            raise ValueError("invalid fixture representation")
        raw = body.encode("utf-8")
        total += len(raw)
        if (len(raw)>MAX_PAYLOAD or total>MAX_COLLECTION_BYTES
                or headers.get("ETag")!=etag
                or '"'+sha256(raw).hexdigest()+'"'!=etag):
            raise ValueError("fixture representation changed or exceeded bounds")
        revisions.append(Revision(name,etag,raw))
    if listing()!=(generation,rows):
        raise ValueError("fixture collection changed during observation")
    return Observation(account,collection,generation,tuple(revisions))
