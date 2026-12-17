#!/usr/bin/env python3
"""Sign a release SHA256SUMS file with an Ed25519 publisher key.

The private key is read from ``--private-key`` or the ``UPDATE_SIGNING_KEY``
environment variable (base64 raw seed or PEM). It is never printed or written
into the release directory.
"""

from __future__ import annotations

import argparse
import base64
import binascii
import hashlib
import os
from pathlib import Path

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey


def load_key(text: str) -> Ed25519PrivateKey:
    value = text.strip()
    if not value:
        raise SystemExit("No signing key supplied.")
    if value.startswith("-----BEGIN"):
        return serialization.load_pem_private_key(value.encode("utf-8"), password=None)
    try:
        raw = base64.b64decode(value, validate=True)
    except (ValueError, binascii.Error) as exc:
        raise SystemExit("UPDATE_SIGNING_KEY is not valid base64 or PEM.") from exc
    if len(raw) == 64:
        raw = raw[:32]
    if len(raw) != 32:
        raise SystemExit("An Ed25519 private key must be 32 raw bytes (seed) or PEM.")
    return Ed25519PrivateKey.from_private_bytes(raw)


def public_details(key: Ed25519PrivateKey) -> tuple[str, str]:
    raw = key.public_key().public_bytes(
        encoding=serialization.Encoding.Raw,
        format=serialization.PublicFormat.Raw,
    )
    public = base64.b64encode(raw).decode("ascii")
    key_id = hashlib.sha256(raw).hexdigest()[:16]
    return key_id, public


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Sign InstaTrace SHA256SUMS with Ed25519.")
    parser.add_argument("--sums", type=Path, default=Path("dist/release/SHA256SUMS"))
    parser.add_argument("--private-key", type=Path)
    parser.add_argument("--output", type=Path)
    parser.add_argument("--print-public-key", action="store_true")
    args = parser.parse_args(argv)
    if not args.sums.is_file():
        raise SystemExit(f"SHA256SUMS not found: {args.sums}")
    if args.private_key:
        key_text = args.private_key.read_text(encoding="utf-8")
    else:
        key_text = os.environ.get("UPDATE_SIGNING_KEY", "")
    key = load_key(key_text)
    signature = key.sign(args.sums.read_bytes())
    output = args.output or args.sums.with_name(args.sums.name + ".sig")
    output.write_text(base64.b64encode(signature).decode("ascii") + "\n", encoding="utf-8")
    key_id, public = public_details(key)
    output.chmod(0o644)
    print(f"Signed {args.sums.name} -> {output.name} (key {key_id})")
    if args.print_public_key:
        print(f"PUBLIC KEY: {public}")
        print(f"KEY ID:     {key_id}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
