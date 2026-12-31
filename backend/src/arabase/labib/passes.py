"""The pass Labib's server signs for one of its accounts.

`v1.<payload>.<signature>`, both unpadded base64url. The payload is JSON:

    i  the pass's own id, so it works once
    s  the account's id at Labib
    m  its email address, which Labib has confirmed
    n  the person's name, or absent
    l  their language, "ar" or "en"
    c  the PKCE challenge of the one sign-in request it may answer; absent when
       it only signs the person in
    e  when it runs out, in Unix seconds

The signature is Ed25519 over CONTEXT followed by the payload's bytes. Jadawel holds
only the public key, so nothing here can make a pass.
"""

import base64
import binascii
import json
import re
import time
from dataclasses import dataclass

from django.conf import settings
from django.core.cache import cache
from django.core.exceptions import ValidationError
from django.core.validators import validate_email

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

from arabase.labib.exceptions import LabibPassInvalid
from jadawel.core.user.utils import normalize_email_address

CONTEXT = b"labib-jadawel-pass-v1\n"
MAX_LENGTH = 2048
# Longer than any pass Labib makes. One that claims more is refused, so a used pass
# has to be remembered only this long.
MAX_LIFETIME_SECONDS = 15 * 60
CHALLENGE = re.compile(r"^[A-Za-z0-9_-]{43}$")
IDENTIFIER = re.compile(r"^[A-Za-z0-9_-]{8,64}$")


@dataclass(frozen=True, slots=True)
class LabibPass:
    id: str
    labib_id: str
    email: str
    name: str
    language: str
    challenge: str | None
    expires: int

    @property
    def _used_key(self) -> str:
        return f"arabase_labib_pass:{self.id}"

    def use(self) -> None:
        """
        :raises LabibPassInvalid: When it was used before.
        """

        if not cache.add(self._used_key, 1, timeout=MAX_LIFETIME_SECONDS + 60):
            raise LabibPassInvalid()

    def give_back(self) -> None:
        """What it was used for didn't happen."""

        cache.delete(self._used_key)


def is_enabled() -> bool:
    return bool(settings.LABIB_PUBLIC_KEY)


def _decode(text: str) -> bytes:
    if not re.fullmatch(r"[A-Za-z0-9_-]+", text):
        raise LabibPassInvalid()
    try:
        return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))
    except (binascii.Error, ValueError) as exc:
        raise LabibPassInvalid() from exc


def read_pass(text: str) -> LabibPass:
    """
    Checks a pass and returns what it says. It doesn't use it up, see
    `LabibPass.use`.

    :raises LabibPassInvalid: When it isn't a valid pass.
    """

    if not is_enabled() or len(text) > MAX_LENGTH:
        raise LabibPassInvalid()
    version, _, rest = text.partition(".")
    payload_text, _, signature_text = rest.partition(".")
    if version != "v1":
        raise LabibPassInvalid()
    payload = _decode(payload_text)
    try:
        Ed25519PublicKey.from_public_bytes(
            bytes.fromhex(settings.LABIB_PUBLIC_KEY)
        ).verify(_decode(signature_text), CONTEXT + payload)
        claims = json.loads(payload)
    except (InvalidSignature, ValueError) as exc:
        raise LabibPassInvalid() from exc
    return _read_claims(claims)


def _read_claims(claims) -> LabibPass:
    if not isinstance(claims, dict):
        raise LabibPassInvalid()
    texts = [claims.get(key) for key in ("i", "s", "m")]
    name, challenge, expires = claims.get("n"), claims.get("c"), claims.get("e")
    now = time.time()
    if (
        not all(isinstance(text, str) for text in texts)
        or not IDENTIFIER.match(texts[0])
        or not IDENTIFIER.match(texts[1])
        or not isinstance(expires, int)
        or not now < expires <= now + MAX_LIFETIME_SECONDS
        or (challenge is not None and not isinstance(challenge, str))
        or (challenge is not None and not CHALLENGE.match(challenge))
    ):
        raise LabibPassInvalid()
    email = normalize_email_address(texts[2])
    try:
        validate_email(email)
    except ValidationError as exc:
        raise LabibPassInvalid() from exc
    # Control characters have no place in a name, and it is shown to others.
    name = "".join(c for c in name if c.isprintable()) if isinstance(name, str) else ""
    return LabibPass(
        id=texts[0],
        labib_id=texts[1],
        email=email,
        name=" ".join(name.split())[:150] or email.split("@")[0][:150],
        language="en" if claims.get("l") == "en" else "ar",
        challenge=challenge,
        expires=expires,
    )
