"""Local encrypted event envelopes and conservative display projections."""
import hashlib
import hmac
import json
import os
import re
from pathlib import Path

from cryptography.hazmat.primitives.ciphers.aead import AESGCM


def compact(value):
    return json.dumps(value, separators=(",", ":"), ensure_ascii=False, sort_keys=True, allow_nan=False)


class Vault:
    def __init__(self, path):
        if str(path) == ":memory:":
            key = os.urandom(32)
        else:
            key_path = Path(str(path) + ".key")
            try:
                descriptor = os.open(key_path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
            except FileExistsError:
                key = key_path.read_bytes()
            else:
                key = os.urandom(32)
                with os.fdopen(descriptor, "wb") as target:
                    target.write(key)
                    target.flush()
                    os.fsync(target.fileno())
        if len(key) != 32:
            raise RuntimeError("invalid event store key; restore the matching key from backup")
        self.cipher = AESGCM(key)
        self.hash_key = hmac.digest(key, b"voxguard-event-retry-v1", "sha256")
        self.identifier = hmac.digest(key, b"voxguard-vault-key-v1", "sha256").hex()

    def fingerprint(self, payload, trusted):
        return hmac.new(self.hash_key, bytes([trusted]) + payload, hashlib.sha256).digest()

    def seal(self, payload, key, event_id, trusted):
        aad = compact([*key, event_id, trusted]).encode()
        nonce = os.urandom(12)
        return nonce + self.cipher.encrypt(nonce, payload, aad)

    def open(self, payload, key, event_id, trusted):
        aad = compact([*key, event_id, trusted]).encode()
        return self.cipher.decrypt(payload[:12], payload[12:], aad)


_NUMERIC = re.compile(r"(?<!\w)\+?\d[\d .()-]{1,}\d(?!\w)")
_EMAIL = re.compile(r"\S+@\S+")
_TOKEN = re.compile(r"\b(?=\w{8,}\b)(?=\w*\d)\w+\b")
_SECRET = re.compile(
    r"\b(password|pin|otp|cvv|security code|one.time code)"
    r"(\s*(?:is|was|equals|[:=])\s*)[^\s.,;!?]+", re.I,
)


def timeline_entry(event, trusted):
    data = event.model_dump(mode="json")
    text = data["text"]
    if event.role == "user" and text:
        text = "[caller speech masked]"
    elif text:
        text = _EMAIL.sub("[email masked]", text)
        text = _SECRET.sub(r"\1\2[masked]", text)
        text = _TOKEN.sub("[token masked]", text)
        text = _NUMERIC.sub("[digits masked]", text)
    data["text"] = text
    data["trusted"] = trusted
    data["metadata"] = {k: v for k, v in event.metadata.items() if k in {"scope", "action", "result"}}
    return data
