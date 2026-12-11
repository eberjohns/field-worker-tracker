"""Container health checks for the api and worker services (docker-compose.vps.yml, .prod.yml).

    python -m fw.healthcheck api      storage writable, and the API answers /health/ready
    python -m fw.healthcheck worker   storage writable, and the worker's heartbeat is fresh

Exit 0 = healthy, 1 = not; the reason goes to stdout, which Docker keeps in the container's
health log (`docker inspect`). The storage check is there because a volume left owned by another
user made every upload and export fail while both containers looked healthy (the client's
server, 11 Dec 2026: an older setup's root-owned volume; runbook 11 §2.8 has the fix).

Kept to the standard library: Docker runs it every 15 to 60 s, so it must start fast and must
not load the app.
"""

from __future__ import annotations

import os
import sys
import time
import urllib.request
from collections.abc import Mapping
from pathlib import Path

# The worker touches this file every 30 s while its loop runs (fw/worker.py HEARTBEAT_FILE).
HEARTBEAT_FILE = Path("/tmp/fw-worker-heartbeat")
HEARTBEAT_MAX_AGE_S = 300
READY_URL = "http://127.0.0.1:8000/health/ready"


def storage_problems(env: Mapping[str, str] | None = None) -> list[str]:
    """What stops this process writing its files: uploads (LOCAL_STORAGE_PATH) and archives.

    A folder that doesn't exist yet is fine when the app may create it: its nearest existing
    parent must then be writable.
    """
    env = os.environ if env is None else env
    folders = [
        env.get("LOCAL_STORAGE_PATH", "./storage"),
        env.get("ARCHIVE_STORAGE_PATH", "./storage/archives"),
    ]
    problems = []
    for folder in dict.fromkeys(folders):
        path = Path(folder)
        target = path
        while not target.exists() and target.parent != target:
            target = target.parent
        if not os.access(target, os.W_OK | os.X_OK):
            owner = target.stat().st_uid if target.exists() else "?"
            getuid = getattr(os, "getuid", None)  # POSIX only (the containers)
            uid = getuid() if getuid else "?"
            problems.append(
                f"{target} is not writable by this process (uid {uid}; the folder's owner is uid "
                f"{owner}): uploads and exports fail. Runbook 11 §2.8."
            )
    return problems


def heartbeat_problem(now: float | None = None, path: Path = HEARTBEAT_FILE) -> str | None:
    try:
        age = (time.time() if now is None else now) - path.stat().st_mtime
    except OSError:
        return f"no heartbeat file {path}: the worker's loop has not started"
    if age > HEARTBEAT_MAX_AGE_S:
        return f"the worker's heartbeat is {int(age)} s old (more than {HEARTBEAT_MAX_AGE_S} s)"
    return None


def api_ready_problem(url: str = READY_URL) -> str | None:
    try:
        urllib.request.urlopen(url, timeout=4)  # noqa: S310 - a fixed local URL
    except Exception as exc:  # noqa: BLE001 - any failure means "not ready"
        return f"{url}: {exc}"
    return None


def main(argv: list[str]) -> int:
    role = argv[1] if len(argv) > 1 else ""
    if role not in ("api", "worker"):
        print("usage: python -m fw.healthcheck api|worker")
        return 2
    problems = storage_problems()
    other = api_ready_problem() if role == "api" else heartbeat_problem()
    if other:
        problems.append(other)
    for problem in problems:
        print(problem)
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
