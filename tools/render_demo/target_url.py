"""The Render demo's database for the "Refresh Render demo" workflow (runbook 09 §9).

Reads ``RENDER_DEMO_DATABASE_URL`` (the secret: Render's ``DATABASE_URL`` for
field-worker-tracker-2, ``postgresql+asyncpg://…`` or ``postgresql://…``) and refuses anything
that isn't a Neon database. The client's server never uses Neon, so this keeps the refresh off
it whatever the secret says.

    python tools/render_demo/target_url.py host   # the host, for the run's log
    python tools/render_demo/target_url.py libpq  # the URL psql takes (the workflow masks it)

``libpq`` gives the direct host, not Neon's ``-pooler`` one (a restore shouldn't go through the
connection pooler), with ``sslmode=require``. It never prints the password otherwise.
"""

import os
import sys
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

NEON_SUFFIX = ".neon.tech"


def target() -> tuple[str, str]:
    raw = os.environ.get("RENDER_DEMO_DATABASE_URL", "").strip()
    if not raw:
        sys.exit("RENDER_DEMO_DATABASE_URL is empty: add it to the render-demo environment")
    parts = urlsplit(raw)
    if parts.scheme not in ("postgresql", "postgresql+asyncpg", "postgres"):
        sys.exit(f"Refused: not a PostgreSQL URL (scheme {parts.scheme!r})")
    host = (parts.hostname or "").lower()
    if not host.endswith(NEON_SUFFIX):
        sys.exit(f"Refused: {host or 'no host'} is not a Neon database (*{NEON_SUFFIX})")
    direct = host.replace("-pooler.", ".", 1)
    query = [(k, v) for k, v in parse_qsl(parts.query) if k not in ("ssl", "sslmode")]
    query.append(("sslmode", "require"))
    netloc = parts.netloc.rsplit("@", 1)
    netloc[-1] = netloc[-1].lower().replace(host, direct, 1)
    url = urlunsplit(("postgresql", "@".join(netloc), parts.path, urlencode(query), ""))
    return direct, url


if __name__ == "__main__":
    which = sys.argv[1] if len(sys.argv) > 1 else "host"
    host, url = target()
    print(url if which == "libpq" else host)
