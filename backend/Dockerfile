FROM python:3.12-slim

# Install uv from official binary
COPY --from=ghcr.io/astral-sh/uv:0.13.6 /uv /uvx /bin/

WORKDIR /app

# Enable bytecode compilation
ENV UV_COMPILE_BYTECODE=1
ENV UV_LINK_MODE=copy

# Install the locked dependencies first for layer caching
COPY pyproject.toml uv.lock README.md ./
RUN uv sync --frozen --no-dev --no-install-project

# Copy source code and install project
COPY src/ src/
COPY tools/ tools/
COPY migrations/ migrations/
COPY alembic.ini alembic.ini
RUN uv sync --frozen --no-dev

# The project's virtualenv first on PATH: `python`, `uvicorn` and `alembic` need no `uv run`
# (runbook 11: `docker compose exec api python tools/admin_account.py reset`).
ENV PATH="/app/.venv/bin:$PATH" \
    PYTHONUNBUFFERED=1 \
    UV_NO_SYNC=1 \
    UV_FROZEN=1 \
    UV_CACHE_DIR=/tmp/uv-cache
# (UV_*: `uv run`, Render's start command, uses the installed environment as is: no sync and
# no cache writes as the unprivileged user.)

# Run as an unprivileged user; uploads and archives live in /app/storage (a volume in
# production, which takes this owner when Docker creates it).
RUN useradd --system --uid 10001 --home-dir /app --shell /usr/sbin/nologin fwt \
    && mkdir -p /app/storage/archives \
    && chown -R fwt:fwt /app/storage
USER fwt

EXPOSE 8000

CMD ["sh", "-c", "uvicorn fw.main:app --host 0.0.0.0 --port ${PORT:-8000}"]
