"""Prepare a freshly reset demo stack for the end-to-end tests (plan item 0.4, runbook 07).

Runs after ``tools/reset_database.py`` and before ``tools/seed_demo_activity.py``, against the
running web site (its ``/api`` rewrite) or the API:

1. Signs in as ADMIN001 (the reset tool's ``ChangeMe123!``) and sets the e2e password.
2. Sets the company default password (Settings › Passwords).
3. Imports ``tools/demo_data/FieldWorkerTracker_Demo_Import.xlsx`` (preview, then commit), as
   the Imports page does. MOCK people only.
4. Signs in as one engineer, superintendent and supervisor of the demo and moves each from the
   default to the e2e password, as their first web sign-in does.

The passwords are throwaway values for a throwaway database. ``FW_E2E_PASSWORD`` overrides the
e2e one and ``FW_E2E_DEFAULT_PASSWORD`` the company default: the *Refresh Render demo* workflow
sets both from its secrets, because that data is copied to the demo (runbook 09 §9). Refuses any address that isn't this machine.

    uv run --directory backend python ../tools/e2e/prepare_demo.py --base-url http://localhost:5173
"""

from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path
from urllib.parse import urlparse

import httpx

ROOT = Path(__file__).resolve().parents[2]
WORKBOOK = ROOT / "tools" / "demo_data" / "FieldWorkerTracker_Demo_Import.xlsx"
RESET_ADMIN_PASSWORD = "ChangeMe123!"  # tools/reset_database.py
DEFAULT_PASSWORD = os.environ.get("FW_E2E_DEFAULT_PASSWORD") or "E2e-Default-2026!"
E2E_PASSWORD = os.environ.get("FW_E2E_PASSWORD") or "E2e-Pass-2026!"
# One of each web role in the demo import (runbook 07 §5).
ROLE_USERS = {"ENGINEER": "2901", "SUPERINTENDENT": "2801", "SUPERVISOR": "2701"}


def _check(res: httpx.Response, what: str) -> dict:
    if res.status_code >= 400:
        sys.exit(f"{what}: HTTP {res.status_code}: {res.text[:500]}")
    return res.json() if res.content else {}


def _sign_in(c: httpx.Client, username: str, password: str) -> None:
    """Sign in, move to the e2e password if asked to (or if not on it yet), keep the token."""
    c.headers.pop("Authorization", None)
    res = c.post("/api/v1/auth/login", json={"username": username, "password": password})
    if res.status_code == 401:  # prepared before: already on the e2e password
        password = E2E_PASSWORD
        res = c.post("/api/v1/auth/login", json={"username": username, "password": password})
    tok = _check(res, f"sign in {username}")
    c.headers["Authorization"] = f"Bearer {tok['access_token']}"
    if password != E2E_PASSWORD:
        _check(
            c.post(
                "/api/v1/auth/change-password",
                json={"current_password": password, "new_password": E2E_PASSWORD},
            ),
            f"change password {username}",
        )
        c.headers.pop("Authorization", None)
        tok = _check(
            c.post("/api/v1/auth/login", json={"username": username, "password": E2E_PASSWORD}),
            f"sign in again {username}",
        )
        c.headers["Authorization"] = f"Bearer {tok['access_token']}"
    print(f"- {username}: signed in, role {tok['user']['role']}")


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--base-url", default="http://localhost:5173")
    args = ap.parse_args()
    if urlparse(args.base_url).hostname not in {"localhost", "127.0.0.1"}:
        sys.exit("Refused: the e2e preparation runs only against this machine")

    with httpx.Client(base_url=args.base_url, timeout=300) as c:
        _sign_in(c, "ADMIN001", RESET_ADMIN_PASSWORD)
        _check(
            c.put("/api/v1/settings/default-password", json={"password": DEFAULT_PASSWORD}),
            "set the default password",
        )
        print("- company default password set")

        with WORKBOOK.open("rb") as fh:
            preview = _check(
                c.post(
                    "/api/v1/imports",
                    files={
                        "file": (
                            WORKBOOK.name,
                            fh,
                            "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                        )
                    },
                ),
                "import preview",
            )
        if not preview.get("can_commit"):
            sys.exit(f"import preview can't be committed: {preview.get('summary')}")
        done = _check(c.post(f"/api/v1/imports/{preview['batch_id']}/commit"), "import commit")
        print(
            f"- demo workbook imported: {done.get('status')}, "
            f"{done.get('accounts_on_default_password')} accounts on the default password"
        )

        for role, tally in ROLE_USERS.items():
            _sign_in(c, tally, DEFAULT_PASSWORD)
            me = _check(c.get("/api/v1/auth/me"), f"me {tally}")["user"]
            if me.get("role") != role:
                sys.exit(f"{tally} is {me.get('role')}, expected {role}")
    print("Ready for seed_demo_activity.py")


if __name__ == "__main__":
    main()
