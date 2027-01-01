"""CLI tool to inspect and decrypt FWT yearly archive packages.

Enables compliance auditors and administrators to decrypt and inspect any
archive package (.enc) independently of the web application.

Usage:
  uv run --project backend python tools/decrypt_archive.py archives/archive_2024_xxx.enc [--output decrypted.json] [--key KEY]
"""

import argparse
import os
import sys
import zlib

from fw.core.config import get_settings
from fw.modules.archive.crypto import decrypt_file_chunks, sha256_file
from fw.modules.archive.package import read_package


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

    checksum = sha256_file(args.archive_file)
    print(f"Archive file:     {args.archive_file}")
    print(f"File size:        {os.path.getsize(args.archive_file):,} bytes")
    print(f"SHA-256 Checksum: {checksum}")

    # Read in chunks (PERF-2): a year at pilot size is several GB of JSON.
    print("Decrypting payload using AES-256-GCM...")
    key, summary, last_error = None, None, None
    for candidate in keys:
        if not candidate:
            continue
        try:
            summary = read_package(args.archive_file, candidate)
            key = candidate
            break
        except ValueError as e:
            last_error = e
    if summary is None or key is None:
        print(f"Decryption failed: {last_error or 'no key configured'}")
        print("Please verify that you provided the correct ARCHIVE_ENCRYPTION_KEY.")
        sys.exit(1)

    print()
    print("=" * 60)
    print("ARCHIVE PACKAGE CONTENTS")
    print("=" * 60)
    meta = summary.metadata
    print(f"Archived Year:        {meta.get('year')}")
    print(f"Generated At (UTC):   {meta.get('generated_at')}")
    print(f"  - Raw Mobile Events: {meta.get('event_count', 0):,}")
    print(f"  - Site Visits:       {meta.get('visit_count', 0):,}")
    print(f"  - Tracking Gaps:     {meta.get('gap_count', 0):,}")
    print(f"  - JSON size:         {summary.json_bytes:,} bytes")
    print("=" * 60)

    if args.output:
        # The whole file was authenticated above, so its chunks can be written as they come.
        inflate = zlib.decompressobj(31)
        with open(args.output, "wb") as f:
            for block in decrypt_file_chunks(args.archive_file, key):
                f.write(inflate.decompress(block))
            f.write(inflate.flush())
        print(f"Decrypted JSON written to: {args.output}")
    else:
        print("To save the full decrypted JSON, specify --output <path.json>")


if __name__ == "__main__":
    main()

