#!/usr/bin/env python3
"""Generate an Ed25519 keypair for Clinic Pro license signing.

Run this offline on the seller's trusted computer. Never commit or distribute
the private key. The public key is safe to configure on the clinic server.
"""
import argparse
import base64
from pathlib import Path

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--private", default="clinic-license-private.pem")
    parser.add_argument("--public", default="clinic-license-public.txt")
    args = parser.parse_args()

    private = Ed25519PrivateKey.generate()
    private_bytes = private.private_bytes(
        encoding=serialization.Encoding.PEM,
        format=serialization.PrivateFormat.PKCS8,
        encryption_algorithm=serialization.NoEncryption()
    )
    public_bytes = private.public_key().public_bytes(
        encoding=serialization.Encoding.Raw,
        format=serialization.PublicFormat.Raw
    )
    Path(args.private).write_bytes(private_bytes)
    try:
        Path(args.private).chmod(0o600)
    except OSError:
        pass
    public_text = base64.urlsafe_b64encode(public_bytes).decode("ascii").rstrip("=")
    Path(args.public).write_text(public_text + "\n", encoding="ascii")
    print("Private signing key saved locally. Keep it offline and secret.")
    print("Configure this public key on the server as CLINIC_LICENSE_PUBLIC_KEY:")
    print(public_text)


if __name__ == "__main__":
    main()
