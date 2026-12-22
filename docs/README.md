# Field Worker Tracker: documentation

The single index of the docs. Where things stand today, and what's next: [`status/PROJECT-STATUS.md`](status/PROJECT-STATUS.md).

## Start here

**New developer**
1. Root [`README.md`](../README.md): run it locally.
2. [`SYSTEM-MAP.md`](SYSTEM-MAP.md): how the system fits together (modules, flows, tables, jobs, where each rule lives, the country model).
3. [`status/PROJECT-STATUS.md`](status/PROJECT-STATUS.md): §0 the handover, then owner confirmations, what's built, the queue, open questions.
4. `AGENTS.md` and `.agents/rules/` (conventions), then [15 dev-process](15-dev-process.md) (batches, PRs, checks).
5. [01 product overview](01-product-overview.md), [13 architecture](13-architecture.md), [07 data model](07-data-model.md), [08 API](08-api-spec.md).
6. [`decisions/`](decisions/README.md): ADRs and the decision register.

**Client**
1. **v1.1 documents** (30 Nov 2026, for PDF): [SRS](v1.1/srs-v1.1.md), [architecture](v1.1/architecture-v1.1.md), [database schema](v1.1/database-schema-v1.1.md). They replace the v1.0 PDFs.
2. [01 product overview](01-product-overview.md): scope, including what was removed.
3. [02 roles and permissions](02-roles-and-permissions.md), [03 business rules](03-business-rules.md), [12 reports](12-reports.md).
4. [`import-templates/`](import-templates/README.md): the workbook to fill in, column by column.
5. [`testing/manual-testing-guide.md`](testing/manual-testing-guide.md) and [`demo/demo-flow.md`](demo/demo-flow.md).
6. [`legal/`](legal/01-human-actions.md): items awaiting the client and counsel.

**Mobile team**
- [`mobile/README.md`](mobile/README.md): the files to send, the current contract revision (1.3.0), the mobile proxy and the revision history.

## Precedence when documents disagree
1. **Owner confirmations** (since 18–19 Nov 2026), recorded in [`status/PROJECT-STATUS.md`](status/PROJECT-STATUS.md) §1 and the decision register. They win over the requirements doc and the v1.0 PDFs.
2. The client requirements (`reference/`) and the [decision register](decisions/decision-register.md), with accepted ADRs.
3. The numbered and design docs in this folder.
4. Code comments.

If two documents still disagree, stop and ask the owner. Archived files (`archive/`) never count.

## Numbered reference docs

| # | File | What it answers |
|---|------|-----------------|
| 01 | [product-overview](01-product-overview.md) | What we're building, scope, actors, glossary |
| 02 | [roles-and-permissions](02-roles-and-permissions.md) | Who can do what; accounts and passwords; scope |
| 03 | [business-rules](03-business-rules.md) | Rules and conventions |
| 04 | [scheduling-engine](04-scheduling-engine.md) | Plan, assignments, roster markers, suggestions |
| 05 | [attendance-engine](05-attendance-engine.md) | Events → visits → attendance, overtime, review |
| 06 | [payroll-and-cost](06-payroll-and-cost.md) | Salary structure, month-end draft and approval, budget |
| 07 | [data-model](07-data-model.md) | Every table and column (checked against migration 0031) |
| 08 | [api-spec](08-api-spec.md) | Web API; Appendix A lists every endpoint with its roles |
| 09 | → [mobile/sync-contract](mobile/sync-contract.md) | Moved; the old path is a pointer |
| 10 | [ui-views](10-ui-views.md) | Screens by role |
| 11 | [import-pipeline](11-import-pipeline.md) | Excel import: keys, order, preview, validation |
| 12 | [reports](12-reports.md) | 15 reports, alerts, month-end package, generated history |
| 13 | [architecture](13-architecture.md) | Stack, modules, ports, jobs, deployment (checked against the code 30 Nov 2026) |
| 14 | [nonfunctional](14-nonfunctional.md) | Security, retention, backup, hosting |
| 15 | [dev-process](15-dev-process.md) | Working method, git, definition of done |
| 16 | [company-settings](16-company-settings.md) | Every company setting with its default |
| 17 | [dependencies](17-dependencies.md) | Dependency register |
| 18 | → [mobile/integration-guide](mobile/integration-guide.md) | Moved; the old path is a pointer |
| 19 | [tally-id-and-lifecycle-guide](19-tally-id-and-lifecycle-guide.md) | Tally ID changes, deactivation and reactivation |

Also: [system-versioning.md](system-versioning.md) (how versions are bumped).

## Folders

| Folder | What it's for |
|---|---|
| [`status/`](status/PROJECT-STATUS.md) | The living project status; updated in every batch PR |
| [`mobile/`](mobile/README.md) | Everything for the mobile team: contract, OpenAPI, integration guide, handover |
| [`design/`](design/D1-rebuilt-planner-specification.md) | Screen and flow designs: D1 planner, [D2 leave and reassignment](design/D2-leave-and-reassignment.md), [D3 time rules and attendance](design/D3-time-rules-and-attendance-report.md), [D4 month-end and reports](design/D4-month-end-and-reports.md), [D6 import and setup](design/D6-import-and-setup.md) |
| [`decisions/`](decisions/README.md) | ADRs 001–033 and the [decision register](decisions/decision-register.md) (DEC-01 to DEC-66) |
| [`modules/`](modules/) | Notes per backend module (budget, lookups, payroll, tasks) |
| [`import-templates/`](import-templates/README.md) | The client import workbook and its column reference |
| [`runbooks/`](runbooks/) | Operations: deployment, backup and restore, incidents, sync recovery, admin, performance, demo data, Google Maps keys, Render, archive and retention |
| [`testing/`](testing/manual-testing-guide.md) | The manual test checklist |
| [`demo/`](demo/demo-flow.md) | The 75-minute client demo run sheet |
| [`reviews/`](reviews/) | Audits and performance reports; machine results in `reviews/results/` |
| [`legal/`](legal/01-human-actions.md) | Compliance review, worker notice draft, data inventory and DPIA, breach runbook |
| [`phases/`](phases/README.md) | The original phase plan (historical; work now runs in batches) |
| [`reference/`](reference/) | Client requirements, answers and meeting notes. `reference/client-files/` is git-ignored and never committed |
| [`archive/`](archive/README.md) | Superseded documents, kept for history |
