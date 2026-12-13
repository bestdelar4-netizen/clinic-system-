#!/usr/bin/env python3
"""Create a signed offline Clinic Pro activation code."""
import argparse
import base64
import json
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path

from cryptography.hazmat.primitives import serialization


ALLOWED_FEATURES = {
    "patients", "appointments", "visits", "invoices",
    "reports", "backup", "staff"
}


def b64(data):
    return base64.urlsafe_b64encode(data).decode("ascii").rstrip("=")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--private-key", required=True)
    parser.add_argument("--clinic-id", required=True, type=int)
    parser.add_argument("--days", type=int, default=365)
    parser.add_argument("--features", default="patients,appointments,visits,invoices,reports,backup,staff")
    args = parser.parse_args()

    if args.clinic_id < 1 or not 1 <= args.days <= 3650:
        parser.error("clinic-id must be positive and days must be between 1 and 3650")
    features = sorted(set(item.strip() for item in args.features.split(",") if item.strip()))
    if not features or not set(features).issubset(ALLOWED_FEATURES):
        parser.error("features must be a comma-separated list of supported feature names")

    private = serialization.load_pem_private_key(
        Path(args.private_key).read_bytes(), password=None
    )
    issued = datetime.now(timezone.utc).replace(microsecond=0)
    expires = issued + timedelta(days=args.days)
    payload = {
        "clinic_id": args.clinic_id,
        "license_id": str(uuid.uuid4()),
        "issued_at": issued.isoformat(),
        "expires_at": expires.isoformat(),
        "features": features
    }
    payload_bytes = json.dumps(
        payload, ensure_ascii=False, sort_keys=True, separators=(",", ":")
    ).encode("utf-8")
    signature = private.sign(payload_bytes)
    print(b64(payload_bytes) + "." + b64(signature))


if __name__ == "__main__":
    main()
