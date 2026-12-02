"""CLI tool to inspect and decrypt FWT yearly archive packages.

Enables compliance auditors and administrators to decrypt and inspect any
archive package (.enc) independently of the web application.

Usage:
  uv run --project backend python tools/decrypt_archive.py archives/archive_2024_xxx.enc [--output decrypted.json] [--key KEY]
"""

import argparse
import gzip
import json
import os
import sys

from fw.core.config import get_settings
from fw.modules.archive.crypto import compute_sha256, decrypt_with_any


def main():
    parser = argparse.ArgumentParser(description="Decrypt and inspect a Field Worker Tracker yearly archive package.")
    parser.add_argument("archive_file", help="Path to the encrypted .enc archive file")
    parser.add_argument("--output", "-o", default=None, help="Path to save the decrypted JSON file (optional)")
    parser.add_argument(
        "--key",
        "-k",
        default=None,
        help="Encryption key (default: ARCHIVE_ENCRYPTION_KEY, then ARCHIVE_ENCRYPTION_PREVIOUS_KEYS, as the API reads them)",
    )
    args = parser.parse_args()

    if not os.path.exists(args.archive_file):
        print(f"Error: Archive file not found: {args.archive_file}")
        sys.exit(1)

    settings = get_settings()
    keys = [args.key] if args.key else [settings.ARCHIVE_ENCRYPTION_KEY, *settings.ARCHIVE_ENCRYPTION_PREVIOUS_KEYS]

    with open(args.archive_file, "rb") as f:
        encrypted_bytes = f.read()

    checksum = compute_sha256(encrypted_bytes)
    print(f"Archive file:     {args.archive_file}")
    print(f"File size:        {len(encrypted_bytes):,} bytes")
    print(f"SHA-256 Checksum: {checksum}")

    print("Decrypting payload using AES-256-GCM...")
    try:
        decrypted_bytes = decrypt_with_any(encrypted_bytes, keys)
        if decrypted_bytes[:2] == b"\x1f\x8b":  # archives are gzip-compressed JSON
            decrypted_bytes = gzip.decompress(decrypted_bytes)
    except Exception as e:
        print(f"Decryption failed: {e}")
        print("Please verify that you provided the correct ARCHIVE_ENCRYPTION_KEY.")
        sys.exit(1)

    try:
        data = json.loads(decrypted_bytes.decode("utf-8"))
    except Exception as e:
        print(f"Failed to parse decrypted JSON: {e}")
        sys.exit(1)

    print("\n" + "=" * 60)
    print("ARCHIVE PACKAGE CONTENTS")
    print("=" * 60)
    meta = data.get("metadata", {})
    print(f"Archived Year:        {meta.get('year', data.get('year'))}")
    print(f"Generated At (UTC):   {meta.get('generated_at', data.get('archived_at_utc'))}")
    print(f"  - Raw Mobile Events: {meta.get('event_count', len(data.get('events', []))):,}")
    print(f"  - Site Visits:       {meta.get('visit_count', len(data.get('visits', []))):,}")
    print("=" * 60)

    if args.output:
        with open(args.output, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=2)
        print(f"Decrypted contents written to: {args.output}")
    else:
        print("To save the full decrypted JSON, specify --output <path.json>")


if __name__ == "__main__":
    main()

