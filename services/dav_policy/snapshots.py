# SPDX-License-Identifier: GPL-3.0-or-later
"""Strict offline snapshot envelope for one collection.

Completeness is an assertion by the producer, not proof of authentication or
server enumeration. Only a qualified adapter may attest it for live data.
"""
from dataclasses import dataclass
from types import MappingProxyType
from typing import Mapping
import json

from . import Preview, preview

MAX_INPUT_BYTES = 8 * 1024 * 1024
MAX_RESOURCES = 50000
from .identifiers import MAX_IDENTIFIER_LENGTH, validate_identifier as _identifier

@dataclass(frozen=True)
class Snapshot:
    account: str
    collection: str
    generation: str
    resources: Mapping[str, str]

    @classmethod
    def parse(cls, data):
        if not isinstance(data, dict) or set(data) != {
            "account", "collection", "generation", "complete", "resources"
        }:
            raise ValueError("invalid snapshot envelope")
        if data["complete"] is not True:
            raise ValueError("incomplete snapshot")
        resources = data["resources"]
        if not isinstance(resources, dict) or len(resources) > MAX_RESOURCES:
            raise ValueError("invalid resource map")
        return cls(_identifier(data["account"]), _identifier(data["collection"]),
                   _identifier(data["generation"]),
                   MappingProxyType({_identifier(k): _identifier(v)
                                     for k, v in resources.items()}))

def _unique_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("duplicate JSON member")
        result[key] = value
    return result

def parse_document(raw: bytes):
    if len(raw) > MAX_INPUT_BYTES:
        raise ValueError("snapshot document too large")
    try:
        data = json.loads(raw.decode("utf-8"), object_pairs_hook=_unique_object)
    except (UnicodeError, RecursionError, json.JSONDecodeError) as exc:
        raise ValueError("invalid snapshot document") from exc
    if not isinstance(data, dict) or set(data) != {"base", "local", "remote"}:
        raise ValueError("invalid preview document")
    return data

def preview_document(data, *, max_deletions=0) -> Preview:
    """Fail closed on mismatched collection scope and incomplete snapshots."""
    if not isinstance(data, dict) or set(data) != {"base", "local", "remote"}:
        raise ValueError("invalid preview document")
    base, local, remote = (Snapshot.parse(data[key])
                           for key in ("base", "local", "remote"))
    scope = (base.account, base.collection)
    if any((s.account, s.collection) != scope for s in (local, remote)):
        raise ValueError("snapshot scope mismatch")
    return preview(base.resources, local.resources, remote.resources,
                   max_deletions=max_deletions)
