# Note for the mobile team: a country corrected by mistake (11 Dec 2026)

**Does the app need a change? No.** The endpoints, request and response fields, entity types and
error codes are unchanged; `docs/mobile/openapi-mobile.json` is unchanged and the contract stays
at revision 1.5.0. This note only says what a phone sees when it happens (DEC-87).

## What happens on the server

A worker entered with the wrong country (for example the UAE instead of Saudi Arabia) can now be
**corrected** by an Admin, on the Profile or by re-importing the fixed sheet. Unlike a move
(DEC-86, `note-2026-12-11-country-move.md`), a correction is not dated: the worker was always
in the corrected country. It is allowed only while the worker has **no attendance days and no
phone events** (and no approved payroll or move), so the phone has sent nothing that depends on
the old country.

## What the phone receives

Straight away, the next incremental sync carries the same changes as an applied move:

- a `PROFILE` change;
- `DAY_PLAN` changes for the whole sync window, resolved for the corrected country (its public
  holidays and time rules).

`SETTINGS.timezone` arrives with the next snapshot (sign-in or resync), as for a move.

## Please check (optional)

Nothing new to build. In practice a correction happens before the worker's first day, often
before the app is even signed in, so most phones will get the corrected country in their first
snapshot.
