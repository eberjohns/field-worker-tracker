# Runbook 13: Releasing to the client's server

**The process (owner, 22 Dec 2026):**
- **Every merge to `main`** goes to the **Render demo** (demo data only, runbook 09): our internal test environment. Render deploys main by itself; the **Render demo check** workflow confirms the new version is up and working.
- **The client's server** (`https://fieldtracker.italianplanters.com/`, runbook 11) gets only **tagged releases**, by hand, with **release notes for the client** (`docs/releases/vX.Y.Z.md`), through the **Release to the client server** workflow.
- **Automatic deploys to the client's server are off.** `Deploy staging (automatic)` is kept, off, for a future staging subdomain (the last section).

Copy this checklist into the release's tracking issue or chat, and tick it as you go.

## Checklist

### 1. CI green
- [ ] Every PR in the release is merged to `main`, and **CI passed on main's latest commit** (Actions › CI). The release workflow checks this again and refuses otherwise.
- [ ] The release version is main's `version.json` (for example `1.90.0`, so the release is `v1.90.0`).

### 2. Internal checks on the Render demo
- [ ] The latest **Render demo check** run (Actions › Render demo check; it runs every 20 minutes) says `version: ok` for this version, with the database, the site and its `/api` rewrite ok.
- [ ] Sign in on the Render demo with the demo accounts and walk the release's changes: every item in the notes' *What's new* and *Fixed*, on the screens named there.
- [ ] Walk the main flows once: Dashboard (no red *System needs attention*), Operational Planner, an attendance day, Approvals, a payroll draft (**don't approve a month you'll need again**), and download a report.
- [ ] The automated end-to-end tests passed in CI (the golden-month test and Playwright, once they exist: plan items 0.3 and 0.4).

### 3. Release notes
- [ ] `docs/releases/vX.Y.Z.md`, written for the client from [`TEMPLATE.md`](../releases/TEMPLATE.md), merged to `main` **in the release commit** (the workflow reads it from the tagged commit). Usually it goes in the release's last PR.
- [ ] It covers every change since the previous client release; *What you need to do* and *Phone app* are filled in. No personal data (the repository is public).
- [ ] The release row is added to [`docs/releases/README.md`](../releases/README.md).
- [ ] If the phone app is affected, the mobile team has its note (`docs/mobile/`).

### 4. Backup
- [ ] Settings › System on the client's server shows the **backup** job `ok`, with a success in the last 26 hours. (The deploy takes its own backup first as well, into `predeploy/`.)
- [ ] For a release with migrations: tell the owner, and agree a quiet time. Going back means restoring the predeploy backup (runbook 11 §4 B).

### 5. Deploy
- [ ] Actions › **Release to the client server** › *Run workflow*, branch `main`, version `vX.Y.Z`.
  - A **new** version must be main's latest commit; the workflow tags it.
  - An **existing** tag is deployed as it is: also the way back to an earlier release.
- [ ] The run's first job (*Check the release*) passed: tag, version, notes file, CI.

### 6. Smoke test
- [ ] The *Deploy* job passed: `deploy.sh` ran the smoke test on the server (`infra/smoke-test.sh`: health and database over HTTPS, the sign-in page and its security headers, an upload reaching the API, the running version, every container, the worker's last job run and the last backup). A failed smoke test fails the run; nothing is rolled back by itself (runbook 11 §4).
- [ ] Open `https://fieldtracker.italianplanters.com/` in a private window: the sign-in page loads. (Don't sign in to the client's site from development machines.)

### 7. Deploy summary
- [ ] The run's summary, *Scheduled jobs after the deploy*: `first_pass=done`, every job `ok` (a new job may show `never run` until its time), and the counts of any one-off job in this release.
- [ ] The **GitHub Release** `vX.Y.Z` was published with the notes (the *Publish* job).
- [ ] Send the client the release notes (the GitHub Release link, or the file's text).

## If it goes wrong
- **The check job fails:** read its error. Missing notes → add them in a PR; CI not green → fix main; wrong version → release main's version or an existing tag.
- **The deploy fails:** the server keeps running the old version if the build or migration failed before the switch. Read the run's log (the full log is on the server, `.deploy/logs/`) and runbook 11 §4. Fix forward with a new release, or redeploy the previous release's tag.
- **The tag was made but the deploy failed:** fix and redeploy the **same** tag only if nothing on `main` must change; otherwise make a new version. Never move a tag.

## Where things are
| What | Where |
|---|---|
| Release workflow | `.github/workflows/release-client.yml` |
| Shared deploy steps (SSH, gate, summary) | `.github/workflows/deploy-server.yml` |
| Render demo check | `.github/workflows/demo-check.yml` |
| Automatic deploy (off) | `.github/workflows/deploy-staging.yml` |
| Production on a second hostname (off) | `.github/workflows/deploy-production.yml` (runbook 11 §6.4) |
| The server side | `infra/deploy/deploy.sh`, `infra/deploy/fwt-deploy-gate` (runbook 11 §3, §6) |
| Client server secrets | GitHub environment **staging** (`DEPLOY_*`, runbook 11 §6.2) |

## A future staging subdomain (automatic, off)
`Deploy staging (automatic)` deploys every merge to `main` after CI, once all three are in place:
1. the subdomain's stack on the server: its folder, `.env`, a target in `fwt-deploy-gate` and `deploy.sh` (server work, through the owner);
2. a GitHub environment **`staging-subdomain`** with that stack's `DEPLOY_*` secrets. **Never copy the client server's `staging` secrets there**, or merges would deploy to the client again;
3. repository variables `FWT_STAGING_AUTO_DEPLOY` = `on` and `FWT_STAGING_AUTO_STACK` = the stack's name.
