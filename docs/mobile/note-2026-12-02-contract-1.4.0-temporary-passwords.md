# Note for the mobile team: per-account temporary passwords (contract rev 1.4.0, 2 Dec 2026)

> **Superseded by [`handover-v2.md`](handover-v2.md) (16 Dec 2026)**, which gives the current state at contract revision 1.5.1. Kept for history only: don't send it to the mobile team.

**Does the app need a change? No.** The endpoints, request and response fields and error codes are
the same. The app's current flow already works. We checked `LoginActivity.kt`: on
`must_change_password: true` it opens the first-login dialog and calls
`POST /mobile/auth/change-password` with the password the worker just typed. The only suggested
change is optional: some labels still say "default password" (see the end of this note).

## What changed on the server

1. **No company default password.** The `default_password` / `mobile_default_password` settings
   are gone.
2. **No auto-provisioning.** The first phone sign-in no longer creates an account. A Tally ID
   without an account gets `401 INVALID_CREDENTIALS`, the same reply as a wrong password.
3. **Admin creates every account**, each with its **own random temporary password**, for example
   `Kp7m-4Xq9-Wt2z`. It is 12 letters and digits in 3 groups of 4. It never contains `0`, `O`, `1`,
   `l` or `I`.
   - **New employee:** Admin sees the password once and hands it over.
   - **Import or a whole crew:** Admin downloads printable slips once. Each slip has the
     worker's name, Tally ID and temporary password.
   - **Forgotten password:** Admin uses Reset password and gets a new temporary password, shown
     once.
4. **First sign-in** with the temporary password returns `must_change_password: true`, as before.
   Every other endpoint returns `403 PASSWORD_CHANGE_REQUIRED` until the worker changes it.
5. **Expiry:** the temporary password expires `default_password_max_days` days (7) after it was
   issued. After that, sign-in returns `403 ACCOUNT_LOCKED` with `reason: DEFAULT_PASSWORD_EXPIRED`.
   Show `detail`: it says to ask the Admin for a new password.
6. **Change-password rules**:
   - `new_password` must have at least 8 characters, otherwise `400 PASSWORD_TOO_SHORT`.
   - It can't equal `old_password` (the temporary password), otherwise
     `400 CANNOT_REUSE_DEFAULT_PASSWORD`. The code keeps its name.
   - Before 1.4.0 the server wrongly answered `500` in both cases. Both are `400` now.

## Optional wording in the app

| Where | Now | Suggested |
|---|---|---|
| `dialog_first_login_password.xml` label | Current Default Password | Temporary password |
| `LoginActivity` empty current password | Please enter your current default password. | Please enter your temporary password. |
| `LoginActivity` same password, and the `CANNOT_REUSE_DEFAULT_PASSWORD` message | New password cannot be the company default password. | Choose a new password: it can't be your temporary password. |
| `INVALID_CURRENT_PASSWORD` message | Current default password does not match account. | The temporary password is not correct. |

## Testing

On a test server, an Admin creates a worker in Employees → Add employee and gets their temporary
password. Sign in on the phone with the Tally ID and that password: you get the first-login
dialog. A Tally ID that has no account gets `INVALID_CREDENTIALS`.

Contract: `sync-contract.md` §4, §10 scenarios 1 and 9, and the §14 row for 1.4.0.
