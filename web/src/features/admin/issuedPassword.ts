/**
 * Per-account temporary passwords (owner, 2 Dec 2026). The server returns a new account's or a
 * reset account's temporary password once; this dialog is the only place it is shown. Nothing
 * keeps it: closing the dialog loses it (Reset password again to issue a new one).
 */
export interface IssuedPassword {
  username: string;
  temporary_password: string;
  expires_at?: string | null;
}

/** The fields a reset or create response carries; null when the response has none. */
export function issuedPasswordFrom(body: unknown): IssuedPassword | null {
  if (!body || typeof body !== "object") return null;
  const b = body as Record<string, unknown>;
  const password = b.temporary_password;
  const username = b.username;
  if (typeof password !== "string" || !password || typeof username !== "string") return null;
  const expires = b.expires_at ?? b.temporary_password_expires_at;
  return { username, temporary_password: password, expires_at: typeof expires === "string" ? expires : null };
}
