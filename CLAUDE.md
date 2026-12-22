# CLAUDE.md

This repo's agent instructions live in `AGENTS.md`. Read it at the start of every session, then:

0. **`docs/SYSTEM-MAP.md`** (how the system fits together: modules, the main flows with their tables and jobs, where each rule lives, the country model) and **section 0 of `docs/status/PROJECT-STATUS.md`** (the handover: state, open findings, deploys, tests)
1. `.agents/rules/*` (architecture, conventions, dependencies, documentation, phase workflow, safety, time and money)
2. `docs/decisions/decision-register.md`
3. `docs/status/PROJECT-STATUS.md`: current state, owner confirmations, queued work, open questions (update it in every batch PR)

## Skills
The project's skills are in `.agents/skills/<name>/SKILL.md`. They are not Claude Code skills, so open and follow the matching file yourself:
`add-dependency`, `add-endpoint`, `add-module`, `add-synced-entity`, `db-migration`, `finish-phase`, `import-column`, `start-phase`, `write-adr`.

## Source of truth
`AGENTS.md` makes the client requirements and the decision register the source of truth. Since 18-19 Nov 2026 the **owner confirmations in section 1 of `docs/status/PROJECT-STATUS.md` win** wherever they disagree with the requirements doc or the v1.0 PDFs. If any other documents disagree, stop and ask.

## Working agreement
- **Update `docs/SYSTEM-MAP.md` in the same PR** as any change to a flow, a module's tables, a scheduled job, an event listener or where a rule lives.
- Work is now done in batches, not phases. One batch per branch; plan first and wait for approval; open a PR; never merge it yourself.
- Before saying anything is done, run the backend tests, ruff check and ruff format --check, pyright, lint-imports, alembic check and the web build. Report the results.
- The mobile app is built by another team. Never change it here. If a change affects the app or `docs/mobile/sync-contract.md`, write a note for the mobile team.
- Client data files (`docs/reference/client-files/`) are git-ignored. Read them, but never commit them (golden rule 8).
- Never run anything against a database other than the local docker-compose one. Start it with the repo-root file: `docker compose up -d db` (container `field-worker-tracker-db-1`). Don't use `infra/docker-compose.yml` for the local DB; on the owner's machine its postgis image fails.
- The client's server is changed only by the deploy pipeline, and only for a tagged release with client release notes (GitHub Actions › Release to the client server, then `infra/deploy/deploy.sh`; runbook 13): never SSH to it or run commands there. Merges to `main` deploy to the Render demo (demo data only), our internal test environment. A one-time exception for its first setup ended on 11 Dec 2026.
- The GitHub repo is public. Never commit real worker names, salaries or other personal data; use Tally IDs in docs.
