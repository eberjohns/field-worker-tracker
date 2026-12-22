# 009 - One stack per country, and hosting
Status: Accepted (supersedes ADR-007); the one-stack-per-country part is superseded by DEC-74 (owner, 7 Dec 2026: one server for every country)
Date: 2026-10-30

> **17 Dec 2026:** not built. The hosting part is also replaced: the system runs on the client's Contabo server (DEC-84, runbook 11) with backups on the same server (doc 14 §5). The server's country and the Saudi transfer basis are open (audit PRIV-11, PROJECT-STATUS O16).

## Context
Saudi Arabia's data regulator published draft amendments in October 2026 proposing in-Kingdom storage of personal data, and transfers abroad need a legal basis. In March 2026 the AWS UAE region was physically damaged and some data held in one zone was permanently lost, showing that multiple zones in one region are not enough.

## Decision
- **One stack per country** from the same code and images: the UAE stack now, a **separate Saudi stack inside the Kingdom** when Saudi goes live. All records stay country-keyed; rule packs per country remain (ADR-004).
- UAE hosting: **Azure UAE North** with managed PostgreSQL/PostGIS, zone-redundant HA and geo-redundant backup to UAE Central; quarterly restore drills. An extra encrypted off-region copy only if counsel agrees.
- Management comparisons across countries use non-personal totals.

## Consequences
Two stacks to operate once Saudi starts. Backups stay in-country. Saudi hosting provider is chosen when it launches (availability and legal position re-checked). See `13-architecture.md` section 9, `14-nonfunctional.md` section 11 and `legal/`.
