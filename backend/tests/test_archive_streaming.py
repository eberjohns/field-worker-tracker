"""PERF-2 (pre-pilot audit): the yearly archive is written and read in chunks.

The package keeps its format ([nonce][ciphertext][tag] around gzip JSON), so packages made
before the change still verify, and the whole-file decryption still opens a new one.
"""

import gzip
import json
from pathlib import Path
from typing import Any

import pytest

from fw.modules.archive.crypto import decrypt_payload, encrypt_payload, sha256_file
from fw.modules.archive.package import PackageWriter, read_package, read_package_any

KEY = "streaming-test-key"


def _write(tmp_path: Path, chunks: list[list[dict[str, Any]]]) -> tuple[str, str, str]:
    writer = PackageWriter(str(tmp_path), "pkg.enc", KEY)
    writer.write_text('{"events": [')
    for i, rows in enumerate(chunks):
        writer.write_rows(rows, i == 0)
    meta = {"year": 2020, "event_count": sum(len(c) for c in chunks)}
    writer.write_text(f'], "visits": [], "metadata": {json.dumps(meta)}}}')
    _size, checksum, json_sha = writer.close()
    return writer.path, checksum, json_sha


def test_a_package_written_in_chunks_is_the_same_json(tmp_path: Path):
    chunks = [[{"event_id": f"e{c}-{r}", "note": "ü"} for r in range(300)] for c in range(4)]
    path, checksum, json_sha = _write(tmp_path, chunks)

    assert sha256_file(path) == checksum
    summary = read_package(path, KEY)
    assert summary.json_sha256 == json_sha
    assert summary.metadata == {"year": 2020, "event_count": 1200}

    # the whole-file decryption (and the decrypt tool) still opens it
    payload = json.loads(gzip.decompress(decrypt_payload(Path(path).read_bytes(), KEY)))
    assert [e["event_id"] for e in payload["events"]] == [
        f"e{c}-{r}" for c in range(4) for r in range(300)
    ]
    assert payload["metadata"]["event_count"] == 1200


def test_an_empty_year_is_a_valid_package(tmp_path: Path):
    path, _checksum, _json_sha = _write(tmp_path, [])
    payload = json.loads(gzip.decompress(decrypt_payload(Path(path).read_bytes(), KEY)))
    assert payload["events"] == [] and payload["metadata"]["event_count"] == 0


def test_a_package_from_before_the_change_still_reads(tmp_path: Path):
    old = {"metadata": {"year": 2019, "event_count": 2}, "events": [{}, {}], "visits": []}
    package, _ = encrypt_payload(gzip.compress(json.dumps(old).encode()), KEY)
    path = tmp_path / "old.enc"
    path.write_bytes(package)

    assert read_package_any(str(path), ["", "another-key", KEY]).metadata == old["metadata"]


def test_a_changed_byte_or_a_wrong_key_is_refused(tmp_path: Path):
    path, _checksum, _json_sha = _write(tmp_path, [[{"event_id": "e1"}]])
    with pytest.raises(ValueError):
        read_package(path, "wrong-key")

    data = bytearray(Path(path).read_bytes())
    data[20] ^= 0x01
    Path(path).write_bytes(bytes(data))
    with pytest.raises(ValueError):
        read_package(path, KEY)


def test_an_aborted_package_leaves_no_file(tmp_path: Path):
    writer = PackageWriter(str(tmp_path), "half.enc", KEY)
    writer.write_text('{"events": [')
    writer.abort()
    assert not (tmp_path / "half.enc").exists()
