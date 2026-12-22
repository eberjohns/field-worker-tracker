"""The local file storage adapter (release 1.0, 22 Dec 2026).

In the docker image the API runs as an unprivileged user. The adapter used to create a second
"fallback" folder next to the code (/app/src/storage) and copy every file there, so every save
failed with PermissionError and every report export answered 500. The old folder is now only
read, for files saved there before the storage path was anchored (16 Nov 2026).
"""

from __future__ import annotations

from pathlib import Path

import pytest

from fw.adapters.storage import local
from fw.main import app  # noqa: F401  (registers every model for the shared DB fixtures)


def _exists(path: Path) -> bool:
    """A test-only check of the tmp folder (sync, outside the event loop's concerns)."""
    return path.exists()


@pytest.fixture
def legacy_missing(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """The old folder points somewhere that doesn't exist yet."""
    legacy = tmp_path / "code" / "storage"
    monkeypatch.setattr(local, "LEGACY_DIR", legacy)
    return legacy


async def test_saving_never_creates_or_writes_the_old_folder(
    tmp_path: Path, legacy_missing: Path
) -> None:
    store = local.LocalStorageAdapter(base_path=str(tmp_path / "storage"))
    assert not _exists(legacy_missing)

    ref, size, sha = await store.save("exports/abc/report.xlsx", b"PK-data")

    assert (tmp_path / "storage" / "exports" / "abc" / "report.xlsx").read_bytes() == b"PK-data"
    assert (ref, size, len(sha)) == ("exports/abc/report.xlsx", 7, 64)
    assert not _exists(legacy_missing)
    assert await store.read(ref) == b"PK-data"


async def test_an_unwritable_old_folder_does_not_stop_saving(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """As in the image: creating the old folder would raise; nothing tries to."""
    monkeypatch.setattr(local, "LEGACY_DIR", tmp_path / "code" / "storage")
    real_mkdir = Path.mkdir

    def guarded_mkdir(self: Path, *args: object, **kwargs: object) -> None:
        if "code" in self.parts:
            raise PermissionError(13, "Permission denied", str(self))
        real_mkdir(self, *args, **kwargs)  # type: ignore[arg-type]

    monkeypatch.setattr(Path, "mkdir", guarded_mkdir)
    store = local.LocalStorageAdapter(base_path=str(tmp_path / "storage"))
    ref, _, _ = await store.save("exports/x/r.csv", b"a,b\n")
    assert await store.exists(ref)


async def test_files_saved_in_the_old_folder_are_still_found(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    legacy = tmp_path / "backend" / "storage"
    (legacy / "exports" / "old").mkdir(parents=True)
    (legacy / "exports" / "old" / "r.pdf").write_bytes(b"%PDF-old")
    monkeypatch.setattr(local, "LEGACY_DIR", legacy)

    store = local.LocalStorageAdapter(base_path=str(tmp_path / "storage"))
    assert await store.exists("exports/old/r.pdf")
    assert await store.read("exports/old/r.pdf") == b"%PDF-old"
