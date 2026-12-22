# Pilot plan

Fill in the bracketed fields before the pilot starts.

## 1. Goal
Run Field Worker Tracker for real on a small group, one full payroll month, and find what must change before every crew uses it. The pilot passes when the criteria in section 6 are met.

## 2. Who
| Role | Who (Tally IDs) | Their part |
|---|---|---|
| Owner / project lead | [owner] | decides on problems, talks to the client, watches the deploys |
| Admin (`ADMIN001`) | [person using the Admin account] | accounts, phones, approvals, payroll, the daily system check |
| Engineer(s) | [Tally IDs] | approvals, planning, boundaries |
| Supervisor(s) | [2–3 supervisors] | daily crew checks and comments |
| Workers | [their crews, about 20–40 workers] | carry the phone; report problems to their supervisor |
| Server operator | [person with SSH to the server] | backups, restores, the server (runbook 11) |
| Mobile team | [contact] | the phone app |

**Dates:** from [start, a Monday] to [end], at least one whole calendar month so one payroll runs end to end.
**Sites:** [job numbers], all with boundaries drawn before day 1.

## 3. Before day 1
- [ ] Settings › Passwords: the company default password is set.
- [ ] The pilot crews, their supervisors, worksites and job items are imported or entered; every site and camp has a **boundary**.
- [ ] The Base Planner has the crews' standing pattern; the Operational Planner shows next week.
- [ ] Salary structures are in for every pilot worker (the draft lists anyone missing).
- [ ] Public holidays for the months of the pilot are entered (Settings › Public holidays).
- [ ] The consent notice is published (Settings › Consent notice).
- [ ] Each worker has signed in on their own phone, changed the password and accepted the notice (Users shows *Changed*; the Device tab shows the phone).
- [ ] The restore drill was run on the server this month (runbook 11 §5.4), and Settings › System lists a recent **backup**.
- [ ] UptimeRobot (set up by the owner) checks `/health`.

## 4. How to report a problem
Report it the same day, in [the agreed channel: a WhatsApp group, email, or a shared sheet], with:
1. **date and time** it happened;
2. the worker's **Tally ID** (never their name, salary or a photo of a payslip);
3. **which page or phone screen**, and what you did;
4. **what you expected** and **what happened** (the error text, as shown);
5. a screenshot **without personal data**, if it helps.

The owner sorts each report: **blocking** (people can't work or pay would be wrong), **wrong** (a number or status is wrong but there is a workaround), or **wish** (it works but could be better). Blocking problems go to the developer the same day.

## 5. What to check
**Every day**
| Who | Check |
|---|---|
| Admin | the Dashboard: no red **System needs attention** banner; Approvals and Alerts handled |
| Supervisors | yesterday's attendance for their crew: every planned worker present, or a comment saying why; Live Map shows today's workers |
| Engineers | Approvals cleared; no **TO_BE_COVERED** left for today and tomorrow |
| Owner | after a release: the release run's deploy summary (all jobs ok) |

**Every week**
- Compare a few workers' attendance with the supervisor's own record for the week: hours, overtime, absences.
- Check that phones keep reporting: Devices, *last seen* within a day for every pilot worker.
- Read the open reports from section 4 with the owner.

**At month end**
- Generate the payroll draft for the pilot month; read every issue; compare a sample of workers (at least 5) with a manual calculation.
- Approve only when the sample matches. Workers then see the payslip in the app; ask 2–3 of them to check it.

## 6. The pilot is done when
- [ ] a whole month ran: plans, attendance from the phones, approvals, one approved payroll;
- [ ] the attendance of the sampled workers matches the supervisors' records (differences explained);
- [ ] the payroll sample matches the manual calculation;
- [ ] no blocking problem is open;
- [ ] workers and supervisors can use it without help for a week.

## 7. Known limits during the pilot
- **Backups** are taken once a day and kept **on the same server**: up to a day of entries can be lost on a restore, and everything if the server is lost. An off-server copy is an open client item (doc 14 §5).
- **No email alerts:** problems show on the Admin dashboard only, plus UptimeRobot for the site being down.
- **Open business questions** (PROJECT-STATUS §4, for example how absences are capped and what "gross" means) keep their current defaults until answered.
- The server runs as **staging** until production gets its own hostname.
