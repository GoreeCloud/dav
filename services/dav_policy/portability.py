# SPDX-License-Identifier: GPL-3.0-or-later
"""Bounded, deterministic portable export of synthetic journal revisions.

Not an authenticated export service. Produces plaintext ZIP bytes in memory
only; the trusted fixture caller explicitly selects the complete snapshot.
Original payload bytes are preserved without claiming vCard/iCalendar validity.
No archive extraction, filesystem writes or DAV mutations.
"""
from contextlib import closing
from dataclasses import dataclass
from hashlib import sha256
from io import BytesIO
import json
from zipfile import BadZipFile, ZipFile, ZipInfo, ZIP_STORED

from .snapshots import Snapshot
from .recovery import RecoveryJournal, MAX_PAYLOAD
from .encrypted_recovery import FixturePayloadCodec

MAX_EXPORT_RESOURCES = 64
MAX_EXPORT_PAYLOAD_BYTES = 8 * 1024 * 1024
MAX_MANIFEST_BYTES = 512 * 1024
MAX_ARCHIVE_BYTES = MAX_EXPORT_PAYLOAD_BYTES + MAX_MANIFEST_BYTES + 128 * 1024

def _entry(archive, name, data):
    info = ZipInfo(name, date_time=(1980, 1, 1, 0, 0, 0))
    info.compress_type = ZIP_STORED
    info.create_system = 3
    info.external_attr = 0o100600 << 16
    archive.writestr(info, data)

def export_snapshot(journal: RecoveryJournal, document: dict) -> bytes:
    """Return an all-or-nothing archive; no partial export escapes on failure."""
    if not isinstance(journal.codec, FixturePayloadCodec):
        raise ValueError("encrypted fixture journal required")
    snapshot = Snapshot.parse(document)
    with closing(journal._connect()) as db:
        db.execute("BEGIN")
        return _export_in(journal, db, snapshot)


def _export_in(journal, db, snapshot: Snapshot) -> bytes:
    """Internal exporter using the caller's existing local read transaction."""
    if not isinstance(journal.codec, FixturePayloadCodec):
        raise ValueError("encrypted fixture journal required")
    if len(snapshot.resources) > MAX_EXPORT_RESOURCES:
        raise ValueError("fixture export resource limit exceeded")
    total = 0
    entries = []
    payloads = []
    for idx, (resource, revision) in enumerate(sorted(snapshot.resources.items())):
        data = journal._recover_in(db, snapshot.account, snapshot.collection, resource, revision)
        total += len(data)
        if len(data) > MAX_PAYLOAD or total > MAX_EXPORT_PAYLOAD_BYTES:
            raise ValueError("fixture export payload limit exceeded")
        # Never use caller-controlled resource identifiers as archive paths.
        path = f"resources/{idx:04d}.bin"
        entries.append({"resource": resource, "revision": revision,
                        "path": path, "size": len(data),
                        "sha256": sha256(data).hexdigest()})
        payloads.append((path, data))
    manifest = {"version": 1, "kind": "synthetic_revision_export",
                "account": snapshot.account, "collection": snapshot.collection,
                "generation": snapshot.generation, "resources": entries}
    encoded = json.dumps(manifest, sort_keys=True, ensure_ascii=True,
                         separators=(",", ":")).encode("ascii")
    if len(encoded) > MAX_MANIFEST_BYTES:
        raise ValueError("fixture export manifest limit exceeded")
    output = BytesIO()
    with ZipFile(output, "w") as archive:
        _entry(archive, "manifest.json", encoded)
        for path, data in payloads:
            _entry(archive, path, data)
    return output.getvalue()


@dataclass(frozen=True)
class ExportVerification:
    resource_count: int
    payload_bytes: int
    archive_sha256: str
    external_digest_matched: bool


def verify_export(raw: bytes, expected: dict, *, expected_sha256=None) -> ExportVerification:
    """Check one canonical synthetic export without extraction or mutation.

    Expected scope and revisions come from the caller. Embedded checksums
    are not authentication; an optional independently trusted digest checks
    the complete byte sequence, not its producer's authority.
    """
    if type(raw) is not bytes or len(raw) > MAX_ARCHIVE_BYTES:
        raise ValueError("invalid fixture archive")
    snapshot = Snapshot.parse(expected)
    selected = sorted(snapshot.resources.items())
    if len(selected) > MAX_EXPORT_RESOURCES:
        raise ValueError("fixture export resource limit exceeded")
    digest = sha256(raw).hexdigest()
    if expected_sha256 is not None and (
            type(expected_sha256) is not str or expected_sha256 != digest):
        raise ValueError("fixture archive digest mismatch")
    names = ["manifest.json"] + [f"resources/{i:04d}.bin" for i in range(len(selected))]
    entries, payloads = [], []
    total = 0
    try:
        with ZipFile(BytesIO(raw)) as archive:
            infos = archive.infolist()
            if [info.filename for info in infos] != names:
                raise ValueError("unexpected fixture archive entries")
            for idx, info in enumerate(infos):
                limit = MAX_MANIFEST_BYTES if idx == 0 else MAX_PAYLOAD
                if (info.compress_type != ZIP_STORED or info.flag_bits != 0
                        or info.file_size != info.compress_size
                        or not 0 <= info.file_size <= limit):
                    raise ValueError("invalid fixture archive entry")
                if idx:
                    total += info.file_size
                    if total > MAX_EXPORT_PAYLOAD_BYTES:
                        raise ValueError("fixture export payload limit exceeded")
            manifest_bytes = archive.read(infos[0])
            for (resource, revision), info in zip(selected, infos[1:]):
                data = archive.read(info)
                if len(data) != info.file_size:
                    raise ValueError("invalid fixture archive payload")
                entries.append({"resource": resource, "revision": revision,
                                "path": info.filename, "size": len(data),
                                "sha256": sha256(data).hexdigest()})
                payloads.append((info.filename, data))
    except (BadZipFile, EOFError, OSError, RuntimeError, NotImplementedError) as exc:
        raise ValueError("invalid fixture archive") from exc

    manifest = {"version": 1, "kind": "synthetic_revision_export",
                "account": snapshot.account, "collection": snapshot.collection,
                "generation": snapshot.generation, "resources": entries}
    encoded = json.dumps(manifest, sort_keys=True, ensure_ascii=True,
                         separators=(",", ":")).encode("ascii")
    if manifest_bytes != encoded:
        raise ValueError("fixture archive manifest mismatch")
    # The format is deliberately canonical: reject comments, redundant entries,
    # unrecognized metadata, and bytes outside the expected archive boundary.
    canonical = BytesIO()
    with ZipFile(canonical, "w") as archive:
        _entry(archive, "manifest.json", encoded)
        for name, data in payloads:
            _entry(archive, name, data)
    if canonical.getvalue() != raw:
        raise ValueError("noncanonical fixture archive")
    return ExportVerification(len(selected), total, digest, expected_sha256 is not None)
