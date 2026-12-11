"""The api and worker containers' health checks (fw.healthcheck): storage, readiness, heartbeat."""

import os
import time
from pathlib import Path

import pytest

import fw.main  # noqa: F401  # every model mapped first, as in the app
from fw import healthcheck
from fw.worker import HEARTBEAT_FILE


def _env(tmp_path: Path) -> dict[str, str]:
    return {
        "LOCAL_STORAGE_PATH": str(tmp_path / "storage"),
        "ARCHIVE_STORAGE_PATH": str(tmp_path / "storage" / "archives"),
    }


def test_writable_storage_is_healthy(tmp_path: Path) -> None:
    (tmp_path / "storage" / "archives").mkdir(parents=True)
    assert healthcheck.storage_problems(_env(tmp_path)) == []


def test_a_folder_the_app_may_still_create_is_fine(tmp_path: Path) -> None:
    # Neither folder exists yet: the app creates them under a writable parent.
    assert healthcheck.storage_problems(_env(tmp_path)) == []


def test_storage_owned_by_another_user_is_unhealthy(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    (tmp_path / "storage" / "archives").mkdir(parents=True)
    storage = str(tmp_path / "storage")
    real_access = os.access

    def access(path: object, mode: int) -> bool:  # the volume left owned by root (11 Dec 2026)
        return False if str(path) == storage else real_access(path, mode)  # type: ignore[arg-type]

    monkeypatch.setattr(healthcheck.os, "access", access)
    problems = healthcheck.storage_problems(_env(tmp_path))
    assert len(problems) == 1
    assert "not writable" in problems[0] and "Runbook 11 §2.8" in problems[0]


def test_heartbeat(tmp_path: Path) -> None:
    beat = tmp_path / "beat"
    assert "no heartbeat file" in (healthcheck.heartbeat_problem(path=beat) or "")
    beat.touch()
    now = time.time()
    assert healthcheck.heartbeat_problem(now=now, path=beat) is None
    assert "more than 300 s" in (healthcheck.heartbeat_problem(now=now + 301, path=beat) or "")


def test_the_heartbeat_file_is_the_workers() -> None:
    assert healthcheck.HEARTBEAT_FILE == HEARTBEAT_FILE


def test_main_reports_every_problem(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(healthcheck, "storage_problems", lambda: ["storage: not writable"])
    monkeypatch.setattr(healthcheck, "api_ready_problem", lambda: None)
    monkeypatch.setattr(healthcheck, "heartbeat_problem", lambda: "heartbeat old")
    assert healthcheck.main(["x", "api"]) == 1
    assert capsys.readouterr().out == "storage: not writable\n"
    assert healthcheck.main(["x", "worker"]) == 1
    assert capsys.readouterr().out == "storage: not writable\nheartbeat old\n"
    monkeypatch.setattr(healthcheck, "storage_problems", lambda: [])
    assert healthcheck.main(["x", "api"]) == 0
    assert healthcheck.main(["x", "nope"]) == 2
