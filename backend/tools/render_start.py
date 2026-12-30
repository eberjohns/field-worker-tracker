"""The Render demo's start command (render.yaml ``dockerCommand``; runbook 09 §2).

Render's free plan has no pre-deploy step, so each instance migrates the database, then becomes
the API:

    python tools/render_start.py

It runs from the image's /app folder (alembic.ini, migrations/). A Python file because Render ran
the old ``sh -c "alembic upgrade head && uvicorn ..."`` without a shell: alembic got the ``&&``
as arguments and every deploy failed (30 Dec 2026), while the demo stayed three weeks behind.

If the migration fails, this exits with its error and the deploy fails; the running version keeps
serving.
"""

import os
import sys
from pathlib import Path

from alembic import command
from alembic.config import Config

APP_DIR = Path(__file__).resolve().parents[1]


def main() -> None:
    os.chdir(APP_DIR)
    print("render_start: migrating the database to the code's newest migration", flush=True)
    command.upgrade(Config(str(APP_DIR / "alembic.ini")), "head")
    port = os.environ.get("PORT", "8000")
    print(f"render_start: starting the API on port {port}", flush=True)
    uvicorn = [sys.executable, "-m", "uvicorn", "fw.main:app", "--host", "0.0.0.0", "--port", port]
    os.execv(sys.executable, uvicorn)


if __name__ == "__main__":
    main()
