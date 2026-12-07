/**
 * Messages for accounts on the company default password (owner, 7 Dec 2026). No password is
 * ever returned: the Admin knows the default (Settings › Passwords).
 */

export const RESET_TITLE = "Reset to the company default password?";

export function resetMessage(username: string): string {
  return `'${username}' goes back to the company default password and must choose their own at the next sign-in. Their current password stops working and every session is signed out.`;
}

/** The toast after a reset, from the server's reply. */
export function resetOutcome(body: unknown): { tone: "success" | "warning"; title: string; detail: string } {
  const b = (body ?? {}) as { username?: string; default_password_set?: boolean };
  const who = b.username ? `${b.username}` : "The account";
  return b.default_password_set === false
    ? {
        tone: "warning",
        title: "Reset, but no default password is set",
        detail: `${who} can't sign in until you set the company default password in Settings › Passwords.`,
      }
    : {
        tone: "success",
        title: "Password reset",
        detail: `${who} now signs in with the company default password and must change it.`,
      };
}

/** The toast after Add employee. */
export function createdOutcome(body: unknown): { tone: "success" | "warning"; title: string; detail: string } {
  const b = (body ?? {}) as { username?: string; default_password_set?: boolean };
  const who = b.username ?? "The new account";
  return b.default_password_set === false
    ? {
        tone: "warning",
        title: "Employee created",
        detail: `${who} can't sign in until you set the company default password in Settings › Passwords.`,
      }
    : {
        tone: "success",
        title: "Employee created",
        detail: `${who} signs in with the company default password and must change it at the first sign-in.`,
      };
}
