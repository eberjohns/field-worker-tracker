# Release notes for the client

One file per release delivered to the client's server: `vX.Y.Z.md`, written **for the client's users**, not for developers. The developer's history stays in `CHANGELOG.md`.

- The **Release to the client server** workflow refuses to deploy a version without its file here, and publishes the file as the GitHub Release once the deploy succeeds (runbook 13).
- Copy [`TEMPLATE.md`](TEMPLATE.md). Write in plain words: what people will see, what changed in how they work, and what they must do. Name screens as the user guides do (`docs/user-guide/`).
- **The repository is public:** no worker names, salaries, client file contents, hostnames beyond the site's address, or screenshots with personal data. Use Tally IDs if an example needs one.
- A release covers every change since the previous release to the client, not only the last PR. `git log --oneline v<previous>..v<this>` and the CHANGELOG sections between the two versions list them.

| Release | Date | Summary |
|---|---|---|
| [v1.111.0](v1.111.0.md) (releases 1 and 2) | 2 Jan 2027 (prepared) | The client's feedback of 22 Dec: variation, escalation filter, report dates, approval after the day, sticky tables, approver details, grade codes by designation, accommodation for workers, role/designation rules, explanations beyond limits, Settings › Countries, the testing option. Migrations 0042–0046. Previous: v1.90.0. |
| [v1.90.0](v1.90.0.md) | 30 Dec 2026 (released) | Saves are confirmed only after they're stored (website and phones). Previous: v1.88.0. |
| [v1.88.0](v1.88.0.md) (release 1.0) | 30 Dec 2026 (released) | Report downloads work again: the export 500s and the downloaded web page. Previous: v1.83.0, deployed automatically before the release process. |
