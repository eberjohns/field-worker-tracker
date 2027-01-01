"""The yearly archive package, written and read in chunks (PERF-2, pre-pilot audit).

A package is gzip-compressed JSON, encrypted with AES-256-GCM: ``[nonce][ciphertext][tag]``,
the format `crypto.encrypt_payload` writes. It used to be built whole in memory (a year at pilot
size is about 7.5 M events, several GB); now each chunk of rows is encoded, compressed,
encrypted and written as it arrives, so memory stays at one chunk. The JSON is the same object,
with ``metadata`` last because the counts are known only at the end; readers look it up by key.

Everything here is blocking (CPU and file work): the service calls it through
``asyncio.to_thread`` so the event loop keeps serving requests.
"""

from __future__ import annotations

import hashlib
import json
import os
import zlib
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from fw.modules.archive.crypto import StreamEncryptor, decrypt_file_chunks
from fw.modules.archive.repository import json_rows

_GZIP_WBITS = 31  # zlib's gzip container, as `gzip.compress` writes
_EDGE_BYTES = 64 * 1024  # the start and end of the JSON kept to find the metadata


class PackageWriter:
    """Write a package to a new file, chunk by chunk. Call `close`, or `abort` on failure."""

    def __init__(self, storage_dir: str, file_name: str, secret: str | bytes) -> None:
        Path(storage_dir).mkdir(parents=True, exist_ok=True)
        self.path = str(Path(storage_dir) / file_name)
        self._file = open(self.path, "xb")  # noqa: SIM115  (closed in close/abort)
        self._encryptor = StreamEncryptor(secret)
        self._gzip = zlib.compressobj(6, zlib.DEFLATED, _GZIP_WBITS)
        self._plain = hashlib.sha256()
        self._file.write(self._encryptor.header())

    def write_text(self, text: str) -> None:
        data = text.encode("utf-8")
        self._plain.update(data)
        compressed = self._gzip.compress(data)
        if compressed:
            self._file.write(self._encryptor.update(compressed))

    def write_rows(self, rows: list[dict[str, Any]], first: bool) -> None:
        """A chunk of rows inside a JSON array; `first` for the array's first chunk."""
        text = ", ".join(json.dumps(row, ensure_ascii=False) for row in json_rows(rows))
        self.write_text(text if first else ", " + text)

    def close(self) -> tuple[int, str, str]:
        """Finish the file: (size in bytes, SHA-256 of the file, SHA-256 of the JSON)."""
        tail = self._gzip.flush()
        self._file.write(self._encryptor.update(tail) + self._encryptor.finalize())
        self._file.close()
        return os.path.getsize(self.path), self._encryptor.checksum, self._plain.hexdigest()

    def abort(self) -> None:
        """Close and delete the unfinished file."""
        self._file.close()
        if os.path.exists(self.path):
            os.remove(self.path)


@dataclass(frozen=True)
class PackageSummary:
    metadata: dict[str, Any]
    json_sha256: str
    json_bytes: int


def _metadata(head: bytes, tail: bytes) -> dict[str, Any]:
    """The ``metadata`` object: first in packages before v1.113.0, last since."""
    decoder = json.JSONDecoder()
    if head.startswith(b'{"metadata": '):
        text = head.decode("utf-8", errors="ignore")
        return decoder.raw_decode(text, len('{"metadata": '))[0]
    at = tail.rfind(b'"metadata": ')
    if at < 0:
        raise ValueError("The archive has no metadata.")
    text = tail[at:].decode("utf-8", errors="ignore")
    return decoder.raw_decode(text, len('"metadata": '))[0]


def read_package(path: str, secret: str | bytes) -> PackageSummary:
    """Decrypt and decompress a whole package in chunks, checking its tag and gzip stream.

    Raises ValueError for a wrong key, a changed byte, or a broken gzip or JSON end.
    """
    inflate = zlib.decompressobj(_GZIP_WBITS)
    sha = hashlib.sha256()
    head = b""
    tail = b""
    size = 0
    for block in decrypt_file_chunks(path, secret):
        try:
            plain = inflate.decompress(block)
        except zlib.error as err:
            # what a wrong key gives, within the first chunk (no need to read the whole file)
            raise ValueError(
                "Archive decryption failed: wrong key, or the file is damaged."
            ) from err
        if not plain:
            continue
        sha.update(plain)
        size += len(plain)
        if len(head) < _EDGE_BYTES:
            head += plain[: _EDGE_BYTES - len(head)]
        tail = (tail + plain)[-_EDGE_BYTES:]
    rest = inflate.flush()
    if rest:
        sha.update(rest)
        size += len(rest)
        tail = (tail + rest)[-_EDGE_BYTES:]
    if not inflate.eof:
        raise ValueError("The archive's gzip stream is incomplete.")
    return PackageSummary(_metadata(head, tail), sha.hexdigest(), size)


def read_package_any(path: str, secrets: list[str]) -> PackageSummary:
    """`read_package` with the first key that opens it: the current key, then earlier ones."""
    last: ValueError | None = None
    for secret in secrets:
        if not secret:
            continue
        try:
            return read_package(path, secret)
        except ValueError as err:
            last = err
    raise last or ValueError("No archive encryption key is configured.")
