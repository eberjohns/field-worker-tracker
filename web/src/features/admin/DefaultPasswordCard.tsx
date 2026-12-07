import React, { useCallback, useEffect, useState } from "react";
import { KeyRound } from "lucide-react";

import { Button, TextField, ensureOk, useToast } from "../../ui";

interface DefaultPasswordStatus {
  is_set: boolean;
  set_at: string | null;
  accounts_on_default: number;
  max_days: number;
}

/**
 * Settings › Passwords (owner, 7 Dec 2026): the company default password. New employees,
 * imported accounts and resets sign in with it and must choose their own at the first sign-in.
 * The server keeps only its hash, so it is never shown; the Admin can set a new one.
 */
export const DefaultPasswordCard: React.FC<{ token: string | null; isAdmin: boolean }> = ({ token, isAdmin }) => {
  const toast = useToast();
  const [status, setStatus] = useState<DefaultPasswordStatus | null>(null);
  const [password, setPassword] = useState("");
  const [confirm, setConfirm] = useState("");
  const [touched, setTouched] = useState(false);
  const [saving, setSaving] = useState(false);

  const load = useCallback(async () => {
    if (!isAdmin) return;
    try {
      const res = await fetch("/api/v1/settings/default-password", {
        headers: token ? { Authorization: `Bearer ${token}` } : {},
      });
      await ensureOk(res, "Could not load the default password status.");
      setStatus((await res.json()) as DefaultPasswordStatus);
    } catch (err) {
      toast.error(err, "Could not load the default password status.");
    }
  }, [token, isAdmin, toast]);

  useEffect(() => {
    void load();
  }, [load]);

  const mismatch = touched && confirm !== password ? "The two passwords don't match." : undefined;

  const save = async (e: React.FormEvent) => {
    e.preventDefault();
    setTouched(true);
    if (!password || password !== confirm) return;
    setSaving(true);
    try {
      const res = await fetch("/api/v1/settings/default-password", {
        method: "PUT",
        headers: { "Content-Type": "application/json", ...(token ? { Authorization: `Bearer ${token}` } : {}) },
        body: JSON.stringify({ password }),
      });
      await ensureOk(res, "Could not set the default password.");
      const next = (await res.json()) as DefaultPasswordStatus;
      setStatus(next);
      setPassword("");
      setConfirm("");
      setTouched(false);
      toast.success(
        "Default password set",
        next.accounts_on_default > 0
          ? `${next.accounts_on_default} account(s) that haven't chosen their own password now use it.`
          : undefined,
      );
    } catch (err) {
      toast.error(err, "Could not set the default password.");
    } finally {
      setSaving(false);
    }
  };

  return (
    <div className="space-y-4">
      <div>
        <h3 className="flex items-center gap-2 text-base font-semibold text-slate-900">
          <KeyRound className="h-4 w-4 text-indigo-600" /> Company default password
        </h3>
        <p className="mt-1 text-xs text-slate-500">
          New employees, imported accounts and anyone you reset sign in with their Tally ID and this password, on the web
          and the phone. They must choose their own password at the first sign-in, and can't keep this one. If they
          don't sign in within {status?.max_days ?? 7} days (<code>default_password_max_days</code>), the account locks
          until you reset it. Only a scrambled copy is stored, so it can't be shown again: tell people the password
          yourself.
        </p>
      </div>

      {isAdmin && status && (
        <div
          className={`rounded-lg border p-3 text-xs ${status.is_set ? "border-slate-200 bg-slate-50 text-slate-700" : "border-amber-200 bg-amber-50 text-amber-900"}`}
          data-testid="default-password-status"
        >
          {status.is_set ? (
            <>
              Set on <span className="font-semibold">{status.set_at ? new Date(status.set_at).toLocaleString() : "–"}</span>.{" "}
              <span className="font-semibold">{status.accounts_on_default}</span> active account(s) still use it.
            </>
          ) : (
            <>
              <span className="font-semibold">No default password is set.</span> Accounts that haven't chosen their own
              password ({status.accounts_on_default}) can't sign in until you set one.
            </>
          )}
        </div>
      )}

      {isAdmin ? (
        <form onSubmit={save} className="grid gap-3 sm:grid-cols-2" noValidate>
          <TextField
            label={status?.is_set ? "New default password" : "Default password"}
            type="password"
            autoComplete="new-password"
            value={password}
            onChange={(e) => setPassword(e.target.value)}
            hint="At least 8 characters."
          />
          <TextField
            label="Type it again"
            type="password"
            autoComplete="new-password"
            value={confirm}
            onChange={(e) => setConfirm(e.target.value)}
            error={mismatch}
          />
          <div className="sm:col-span-2">
            <Button type="submit" variant="primary" disabled={saving || !password}>
              {saving ? "Saving…" : status?.is_set ? "Change default password" : "Set default password"}
            </Button>
            {status?.is_set && (
              <p className="mt-2 text-xs text-slate-500">
                Changing it moves everyone still on the old default to the new one (their 7 days start again). People who
                chose their own password aren't affected.
              </p>
            )}
          </div>
        </form>
      ) : (
        <p className="text-xs text-slate-500">Only the Admin can see or change the default password.</p>
      )}
    </div>
  );
};
