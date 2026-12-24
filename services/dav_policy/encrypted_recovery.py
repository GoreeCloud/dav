# SPDX-License-Identifier: GPL-3.0-or-later
"""Authenticated payload encryption for the synthetic recovery journal.

Uses the established cryptography AESGCM API. Caller supplies a fixture key.
Account/collection/resource/revision metadata is not encrypted. No identity
authentication, production key storage, rotation, or access-control claim.
"""
import json
import os
from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

class FixturePayloadCodec:
    format_id = "aes256-gcm-fixture-v1"
    def __init__(self, key: bytes):
        if not isinstance(key, bytes) or len(key) != 32:
            raise ValueError("256-bit fixture key required")
        self._aead = AESGCM(key)
    @staticmethod
    def _aad(scope):
        return json.dumps(["GoreeCloud DAV fixture journal v1", *scope],
                          ensure_ascii=True, separators=(",", ":")).encode("ascii")
    def seal(self, scope, plaintext):
        nonce = os.urandom(12)
        return nonce + self._aead.encrypt(nonce, plaintext, self._aad(scope))
    def open(self, scope, stored):
        if not isinstance(stored, bytes) or len(stored) < 28:
            raise ValueError("invalid encrypted revision")
        try:
            return self._aead.decrypt(stored[:12], stored[12:], self._aad(scope))
        except InvalidTag as exc:
            raise ValueError("encrypted revision authentication failed") from exc
