"""Passes as Labib's server makes them. The same format is tested at Labib's side."""

import base64
import json
import secrets
import time

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

KEY = Ed25519PrivateKey.from_private_bytes(bytes(range(32)))
PUBLIC_KEY = KEY.public_key().public_bytes_raw().hex()


def _b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


def make_pass(key=KEY, context=b"labib-jadawel-pass-v1\n", **claims):
    claims = {
        "i": secrets.token_urlsafe(12),
        "s": "acct_00000001",
        "m": "noura@example.com",
        "n": "نورة",
        "l": "ar",
        "e": int(time.time()) + 600,
        **claims,
    }
    payload = json.dumps(
        {name: value for name, value in claims.items() if value is not None}
    ).encode()
    return f"v1.{_b64(payload)}.{_b64(key.sign(context + payload))}"
