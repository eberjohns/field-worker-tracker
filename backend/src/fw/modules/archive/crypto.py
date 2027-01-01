"""Cryptographic utilities for yearly archive encryption and verification.

Implements AES-256-GCM authenticated encryption with SHA-256 checksums per docs/14-nonfunctional.md.
"""

import hashlib
import os
from collections.abc import Iterator
from typing import Final

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

NONCE_LENGTH_BYTES: Final[int] = 12  # Standard 96-bit nonce for AES-GCM


def derive_key(secret: str | bytes) -> bytes:
    """Derive a fixed 256-bit (32-byte) key from the configured archive encryption secret."""
    if isinstance(secret, str):
        secret_bytes = secret.encode("utf-8")
    else:
        secret_bytes = secret
    return hashlib.sha256(secret_bytes).digest()


def compute_sha256(data: bytes) -> str:
    """Compute the SHA-256 hexadecimal checksum of raw data."""
    return hashlib.sha256(data).hexdigest()


def encrypt_payload(data: bytes, secret: str | bytes) -> tuple[bytes, str]:
    """Encrypt payload using AES-256-GCM and return (encrypted_bytes, sha256_checksum).

    The resulting encrypted bytes format is:
      [12 bytes nonce] + [ciphertext and 16 bytes authentication tag]
    """
    key = derive_key(secret)
    aesgcm = AESGCM(key)
    nonce = os.urandom(NONCE_LENGTH_BYTES)
    ciphertext = aesgcm.encrypt(nonce, data, associated_data=None)
    encrypted_package = nonce + ciphertext
    checksum = compute_sha256(encrypted_package)
    return encrypted_package, checksum


def decrypt_payload(encrypted_package: bytes, secret: str | bytes) -> bytes:
    """Decrypt an AES-256-GCM package.

    Raises:
        ValueError: If package is too short or authentication tag is invalid (corrupted/tampered).
    """
    if len(encrypted_package) < NONCE_LENGTH_BYTES + 16:
        raise ValueError("Encrypted package is too short to be a valid AES-GCM payload.")

    key = derive_key(secret)
    aesgcm = AESGCM(key)
    nonce = encrypted_package[:NONCE_LENGTH_BYTES]
    ciphertext = encrypted_package[NONCE_LENGTH_BYTES:]

    try:
        decrypted_data = aesgcm.decrypt(nonce, ciphertext, associated_data=None)
        return decrypted_data
    except InvalidTag as err:
        raise ValueError(
            "Archive decryption failed: authentication tag mismatch or corrupted file."
        ) from err


def decrypt_with_any(encrypted_package: bytes, secrets: list[str]) -> bytes:
    """Decrypt with the first key that fits: the current key, then earlier keys (rotation).

    Raises:
        ValueError: If no key opens the package.
    """
    last: ValueError | None = None
    for secret in secrets:
        if not secret:
            continue
        try:
            return decrypt_payload(encrypted_package, secret)
        except ValueError as err:
            last = err
    raise last or ValueError("No archive encryption key is configured.")


# --- Streaming (PERF-2): the same package format, written and read in chunks ---------------
# AES-GCM's output is the same whether it is computed at once or piece by piece, so a streamed
# package is [nonce][ciphertext][16-byte tag], exactly what `encrypt_payload` writes, and
# `decrypt_payload` still opens it (for a small one).

TAG_LENGTH_BYTES: Final[int] = 16
STREAM_CHUNK_BYTES: Final[int] = 1 << 20


class StreamEncryptor:
    """Encrypt a package in chunks; `checksum` is the SHA-256 of every byte returned."""

    def __init__(self, secret: str | bytes) -> None:
        nonce = os.urandom(NONCE_LENGTH_BYTES)
        self._encryptor = Cipher(algorithms.AES(derive_key(secret)), modes.GCM(nonce)).encryptor()
        self._sha = hashlib.sha256()
        self._header = nonce

    def header(self) -> bytes:
        """The nonce: the package's first bytes."""
        self._sha.update(self._header)
        return self._header

    def update(self, data: bytes) -> bytes:
        out = self._encryptor.update(data)
        self._sha.update(out)
        return out

    def finalize(self) -> bytes:
        """The last ciphertext and the authentication tag."""
        out = self._encryptor.finalize() + self._encryptor.tag
        self._sha.update(out)
        return out

    @property
    def checksum(self) -> str:
        return self._sha.hexdigest()


def sha256_file(path: str, chunk: int = STREAM_CHUNK_BYTES) -> str:
    """The SHA-256 of a file, read in chunks."""
    sha = hashlib.sha256()
    with open(path, "rb") as f:
        while block := f.read(chunk):
            sha.update(block)
    return sha.hexdigest()


def decrypt_file_chunks(
    path: str, secret: str | bytes, chunk: int = STREAM_CHUNK_BYTES
) -> Iterator[bytes]:
    """Decrypt a package file in chunks.

    The chunks are unauthenticated until the iterator ends: only a complete pass proves the
    file is intact. A wrong key or a changed byte raises ValueError at the end.
    """
    size = os.path.getsize(path)
    if size < NONCE_LENGTH_BYTES + TAG_LENGTH_BYTES:
        raise ValueError("Encrypted package is too short to be a valid AES-GCM payload.")
    with open(path, "rb") as f:
        nonce = f.read(NONCE_LENGTH_BYTES)
        f.seek(size - TAG_LENGTH_BYTES)
        tag = f.read(TAG_LENGTH_BYTES)
        f.seek(NONCE_LENGTH_BYTES)
        decryptor = Cipher(algorithms.AES(derive_key(secret)), modes.GCM(nonce, tag)).decryptor()
        remaining = size - NONCE_LENGTH_BYTES - TAG_LENGTH_BYTES
        while remaining > 0:
            block = f.read(min(chunk, remaining))
            remaining -= len(block)
            yield decryptor.update(block)
        try:
            yield decryptor.finalize()
        except InvalidTag as err:
            raise ValueError(
                "Archive decryption failed: authentication tag mismatch or corrupted file."
            ) from err
