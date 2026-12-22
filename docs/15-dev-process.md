# 15 - Development Process

## 1. Roles in the loop
The owner (product owner/PM) decides scope, answers business questions, reviews and **merges every pull request**. The agent (Claude Code, run in this repository, reading `CLAUDE.md` → `AGENTS.md` and `.agents/`) plans, writes code, tests and docs, and opens pull requests; it never merges. QA is handled by the testing team using `testing/manual-testing-guide.md`.

## 2. Working in batches
The build started as **phases** (`phases/`, now historical). Since 19 Nov 2026 the work is done in **batches**:
1. The owner sends a batch (a list of items). The queue and its order live in `status/PROJECT-STATUS.md`.
2. One branch and one PR per batch, stacked on the previous PR when needed. The agent works without plan-approval stops, except for: a mobile contract change, deleting or rewriting existing data, a dependency with a licence or cost, credentials or API keys, and business rules the docs don't answer. Choices it makes are listed under "Decisions I made" in the PR.
3. Before saying a batch is done, the agent runs the backend tests, `ruff check`, `ruff format --check`, `pyright`, `lint-imports`, `alembic check` and the web lint, tests and build, and reports the results in the PR.
4. Every batch PR updates `CHANGELOG.md` and `status/PROJECT-STATUS.md`. A change that affects the phone app or `mobile/sync-contract.md` comes with a note for the mobile team.
5. The owner reviews, runs it and merges.
Corrections that repeat become rules or skills (`.agents/`).

## 3. Git
- **GitHub Flow**: protected `main` (PR required, CI required, no direct pushes, linear history via squash merge).
- Branch names: `feat/<module>-<short>`, `fix/<short>`, `docs/<short>`, `chore/<short>`.
- **Conventional Commits**: `feat(scheduling): add recommendation ranking`, `fix(sync): ...`, `docs: ...`, `chore: ...`, `refactor: ...`. Breaking contract changes: `feat(mobile)!:`.
- Tags: `vMAJOR.MINOR.PATCH` for releases. The mobile contract has its own version (`X-Contract-Version`).
- `CODEOWNERS` per module once the team grows. Never commit `.env`, secrets, or client data files.

## 4. Pull request template (`.github/pull_request_template.md`)
```
## What and why
## Related issue / milestone
## Changes (by module)
## Docs updated (list files) and ADR added? 
## Migration? (yes/no, reversible? rollback notes)
## API / mobile contract change? (yes/no; if yes, changelog + approval)
## Settings or rule-pack values touched? (PROPOSED decisions respected?)
## How to try it
## Screenshots (UI)
```

## 5. Definition of Ready / Done
**Ready**: acceptance criteria written, relevant docs identified, decisions it depends on are CONFIRMED or explicitly PROPOSED-with-setting.
**Done**: code merged via reviewed PR; CI green (lint, types, import boundaries, migration check); docs and `CHANGELOG.md` updated; ADR written for design decisions; audit entries for state changes; permission and scope checks in place; no secrets or client data committed; demo-able in staging.

## 6. Review checklist for AI-written code
- Does it respect module boundaries (no cross-module internals) and keep `rules/` pure?
- Time: UTC stored, work date from site country, no naive datetimes? Money: `Decimal`, no floats?
- Is every list/detail query **scope-filtered**? Is the permission dependency present?
- Raw events and finalized records untouched (append-only respected)?
- Settings/rule-pack values used instead of constants? PROPOSED decisions behind settings?
- Migration reversible, indexes added, spatial indexes where needed?
- Sync: does the change emit the right domain event so affected workers get `sync_changes`?
- Errors use stable codes; no secrets/PII in logs.
- Docs and changelog updated; ADR if a design choice was made.

## 7. CI pipeline (GitHub Actions)
On every PR: install with `uv`; `ruff check` and `ruff format --check`; `pyright`; `import-linter`; `alembic upgrade head` on a PostGIS service container then `alembic check` (models match migrations); the backend tests, including the **golden-month test** (`docs/testing/golden-month.md`: a whole payroll month through the real API against hand-worked hours and money); OpenAPI export and diff (flag mobile-contract changes); web `tsc`, lint and build; the web's **end-to-end tests** (workflow *E2E*, `web/e2e/README.md`: Playwright on the docker stack with the demo data, screenshots as an artifact); dependency and secret scans. On merge to `main`: Render deploys the demo and *Render demo check* verifies it. The client's server: tagged releases by hand (runbook 13, DEC-91).

## 8. Environments
local (docker-compose) -> staging (client demos, anonymized/fictional data) -> production. Promote the same image. Feature flags for unfinished work.

## 9. Local setup (target state after M0)
```
cp .env.example .env
docker compose up -d db            # postgres + postgis
cd backend && uv sync && uv run alembic upgrade head
uv run uvicorn fw.main:app --reload
cd ../web && pnpm install && pnpm dev
```
Seed data comes from `tools/seed/` and uses **fictional** people, never client data.

## 10. Agent setup
- Claude Code reads `CLAUDE.md`, which points to `AGENTS.md`, the rules in `.agents/rules/` and the skills in `.agents/skills/<name>/SKILL.md` (opened and followed by hand; they are not Claude Code skills).
- The agent runs only against the local docker-compose database (`docker compose up -d db`); `fw_db` holds the owner's data and is read-only to it; tests use `fw_test`.
- Never commit secrets, `.env*` files, client data files (`docs/reference/client-files/`) or real personal data; the repository is public.

## 11. Dependency policy
Every library, framework and external service is verified before use (release recency, maintenance, licence, compatibility with pinned majors) and recorded with the date in `docs/17-dependencies.md` (rule: `.agents/rules/dependencies.md`, skill: `add-dependency`). Anything not actively released for about 12 months is rejected (as Leaflet was). Versions are pinned with lock files; automated update PRs run monthly; the register is re-checked at the start of each milestone and on major upgrades. Map libraries sit behind a wrapper in `web/src/features/map/`.

## 12. Release and changelog
Keep `CHANGELOG.md` (Keep-a-Changelog format). Each release notes: migrations, settings added, mobile-contract changes. Mobile contract changes are also logged in `mobile/sync-contract.md` (changelog section) and the revisions table in `mobile/README.md`.
