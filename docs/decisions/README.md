# Architecture Decision Records

One decision per file, numbered. Use the `write-adr` skill. Status: Proposed, Accepted, Superseded by NNN.

| # | Title | Status |
|---|---|---|
| 001 | [Modular monolith](001-modular-monolith.md) | Accepted |
| 002 | [Backend and frontend stack](002-stack-fastapi-react.md) | Accepted |
| 003 | [Per-worker sync change log](003-sync-change-log.md) | Accepted |
| 004 | [Country rule packs and per-country deployment](004-country-rule-packs.md) | Superseded in part by 007 |
| 005 | [Immutable events and versioned calculations](005-immutable-events-versioned-calculations.md) | Accepted |
| 006 | [Map stack, tile provider and dependency policy](006-map-stack-and-dependency-policy.md) | **Superseded by 033** (map stack: MapLibre, MapTiler, Nominatim removed); its dependency policy still applies |
| 007 | [Multi-country operation in one deployment](007-multi-country-single-deployment.md) | Superseded by 009 |
| 008 | [Effective-dated configuration and time rules](008-effective-dated-configuration.md) | Accepted |
| 009 | [One stack per country, and hosting](009-country-deployments-and-hosting.md) | Accepted |
| 010 | [Foundation dependency pins and verification](010-foundation-dependency-pins.md) | Accepted; Vite pin amended by 035 |
| 011 | [Transitive scope resolution and session token rotation](011-transitive-scope-and-session-tokens.md) | Accepted |
| 012 | [Time rules resolver hierarchy, field inheritance, and scope](012-time-rules-resolver-and-scope.md) | Accepted |
| 013 | [Import pipeline framework, registry single-source, and salary structures](013-import-pipeline-and-salary-structures.md) | Accepted |
| 014 | [Planner: standing assignments, scheduled work, and roster markers](014-planner-standing-assignments-and-markers.md) | Accepted |
| 015 | [Rebuilt planner architecture: base planner and operational planner](015-rebuilt-planner-base-and-operational.md) | Accepted |
| 016 | [Leave management, temporary reassignments, and approvals inbox](016-leave-and-temporary-reassignment.md) | Accepted |
| 017 | [Mobile authentication, change log synchronization, and events architecture](017-mobile-sync-and-events-architecture.md) | Accepted |
| 018 | [Attendance Engine, PostGIS Enrichment, and Append-Only Immutability](018-attendance-engine-and-review-workflow.md) | Accepted |
| 019 | [Live Location Access Logging, SSE Streaming, and Follow-Up Workflows](019-live-location-access-logging-and-streaming.md) | Accepted |
| 020 | [Month-End Payroll, Salary Revisions, and Dynamic Job Budget](020-month-end-payroll-and-dynamic-budget.md) | Accepted |
| 021 | [Reports Registry, Month-End Archive, and Role Visibility](021-reports-registry-history-and-visibility.md) | Accepted |
| 022 | [Yearly Archive, Data Retention, Privacy Tooling and Operational Hardening](022-archive-retention-and-hardening.md) | Accepted |
| 023 | [Single Standalone System Administrator (Decoupled from Employees)](023-single-standalone-admin.md) | Accepted |
| 024 | [Fixed Crew Hierarchy Structure and Transitive Leadership Inheritance](024-fixed-crew-hierarchy-structure.md) | Accepted |
| 025 | [Batch 5 Audit Fixes: Overtime Alignment, Worker Scheduling, and Multi-Process Safety](025-batch5-audit-fixes.md) | Accepted |
| 026 | [Worksite Scoping, Multi-Supervisor Assignment, RBAC Hardening & Salary Cost Transparency](026-worksite-scoping-salary-cost-transparency.md) | Accepted (scoping amended by 027) |
| 027 | [Worksite-based operational scope](027-worksite-based-operational-scope.md) | Accepted |
| 028 | [Base grade codes, budget warnings, Admin-only salary data](028-base-grade-codes-and-admin-only-salary.md) | Accepted |
| 029 | [Job budget, man-hours and planned vs actual](029-job-budget-and-man-hours.md) | Accepted |
| 030 | [Managed lists for staff types and grade codes](030-managed-lists.md) | Accepted |
| 031 | [Web UI component layer (`web/src/ui`)](031-web-ui-component-layer.md) | Accepted |
| 032 | [Base Planner templates materialised into scheduled work](032-roster-materialisation.md) | Accepted |
| 033 | [Google Maps for the web map stack](033-google-maps-web-map-stack.md) | Accepted (Google Maps only) |
| 034 | [The client's server layout](034-client-server-layout.md) | Accepted (DEC-84: host nginx, rootless Docker, staging for now) |
| 035 | [Vite 6.4 and @vitejs/plugin-react 5](035-vite-6.md) | Accepted (amends 010's Vite pin) |

Every ADR from 001 to 035 is listed above with its status (checked 10 Dec 2026); the next number is 036. Business decisions are in [decision-register.md](decision-register.md) (DEC-01 to DEC-67, with statuses and supersessions).

## Template
```
# NNN - Title
Status: Proposed | Accepted | Superseded by NNN
Date: YYYY-MM-DD
## Context
## Options considered
## Decision
## Why
## Consequences
```
