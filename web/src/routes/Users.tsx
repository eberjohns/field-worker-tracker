import React, { useState, useEffect } from "react";
import { useAuth } from "../context/AuthContext";
import { TemporaryPasswordDialog, issuedPasswordFrom, type IssuedPassword } from "../features/admin/TemporaryPassword";
import { describeError, ensureOk, SkeletonTable, useDialogs, useToast } from "../ui";
import { KeyRound, AlertCircle, RefreshCw, LockOpen } from "lucide-react";

interface UserItem {
  id: string;
  employee_id: string;
  username: string;
  role: string;
  is_active: boolean;
  must_change_password: boolean;
  awaiting_first_password?: boolean;
  last_login_at: string | null;
  locked_until: string | null;
  failed_attempts: number;
  employee_name: string | null;
  version: number;
}

export const UsersAdmin: React.FC = () => {
  const { token, user } = useAuth();
  const dialogs = useDialogs();
  const toast = useToast();
  const [users, setUsers] = useState<UserItem[]>([]);
  const [loading, setLoading] = useState(true);
  const [errorMessage, setErrorMessage] = useState<string | null>(null);
  const [issuedPassword, setIssuedPassword] = useState<IssuedPassword | null>(null);

  const fetchUsers = async () => {
    setLoading(true);
    try {
      const res = await fetch("/api/v1/users?limit=1000", {
        headers: { Authorization: `Bearer ${token}` },
      });
      if (res.ok) {
        const data = await res.json();
        setUsers(data.filter((u: any) => u.username !== "ADMIN001"));
      }
    } catch (err: any) {
      setErrorMessage("Failed to load users");
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    if (user?.role === "ADMIN") {
      fetchUsers();
    }
  }, [user]);

  const handleResetPassword = async (userId: string, username: string) => {
    const ok = await dialogs.confirm({
      title: "Issue a new temporary password?",
      message: `'${username}' gets a new temporary password, shown to you once. The current one stops working and every session is signed out.`,
      confirmLabel: "Issue password",
      variant: "destructive",
    });
    if (!ok) return;
    setErrorMessage(null);

    try {
      const res = await fetch(`/api/v1/users/${userId}/reset-password`, {
        method: "POST",
        headers: { Authorization: `Bearer ${token}` },
      });
      await ensureOk(res, "Failed to reset password");
      setIssuedPassword(issuedPasswordFrom(await res.json()));
      fetchUsers();
    } catch (err: any) {
      setErrorMessage(describeError(err, "Failed to reset password").message);
    }
  };

  const handleUnlock = async (userId: string, username: string) => {
    setErrorMessage(null);
    try {
      const res = await fetch(`/api/v1/users/${userId}/unlock`, {
        method: "POST",
        headers: { Authorization: `Bearer ${token}` },
      });
      await ensureOk(res, "Failed to unlock account");
      toast.success(`Account '${username}' unlocked.`);
      fetchUsers();
    } catch (err: any) {
      setErrorMessage(describeError(err, "Failed to unlock account").message);
    }
  };

  const isLocked = (u: UserItem) => !!u.locked_until && new Date(u.locked_until) > new Date();

  if (user?.role !== "ADMIN") {
    return <div className="p-8 text-center text-red-600">Access Restricted to Administrators.</div>;
  }

  return (
    <div className="space-y-6">
      <div className="flex items-center justify-between">
        <div>
          <h2 className="text-2xl font-bold tracking-tight text-slate-900">User Accounts Administration</h2>
          <p className="text-sm text-slate-500 mt-1">Manage system logins, roles, and password resets</p>
        </div>
        <button
          onClick={fetchUsers}
          className="p-2 border border-slate-200 rounded-lg hover:bg-slate-50 text-slate-600"
          title="Refresh"
        >
          <RefreshCw className="h-4 w-4" />
        </button>
      </div>

      {errorMessage && (
        <div className="p-3 bg-red-50 border border-red-200 rounded-lg text-sm text-red-700 flex items-center gap-2">
          <AlertCircle className="h-4 w-4" />
          {errorMessage}
        </div>
      )}

      <div className="bg-white rounded-xl border border-slate-200 overflow-hidden shadow-sm">
        {loading ? (
          <SkeletonTable rows={6} columns={5} className="p-2" />
        ) : (
          <table className="w-full text-left text-sm text-slate-600">
            <thead className="bg-slate-50 border-b border-slate-200 text-xs font-semibold uppercase text-slate-500">
              <tr>
                <th className="p-4">User</th>
                <th className="p-4">Role</th>
                <th className="p-4">Password</th>
                <th className="p-4">Last Login</th>
                <th className="p-4">Account Status</th>
                <th className="p-4 text-right">Actions</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100">
              {users.map((u) => (
                <tr key={u.id} className="hover:bg-slate-50 transition">
                  <td className="p-4">
                    <div className="font-medium text-slate-900">{u.employee_name ?? "—"}</div>
                    <div className="font-mono text-xs text-slate-500">{u.username}</div>
                  </td>
                  <td className="p-4">
                    <span className="px-2 py-0.5 rounded-full text-xs font-semibold bg-slate-100 text-slate-700">
                      {u.role}
                    </span>
                  </td>
                  <td className="p-4">
                    {u.awaiting_first_password ? (
                      <span className="px-2 py-0.5 rounded text-xs bg-slate-100 text-slate-700 font-medium">
                        Not handed out yet
                      </span>
                    ) : u.must_change_password ? (
                      <span className="px-2 py-0.5 rounded text-xs bg-amber-100 text-amber-800 font-medium">
                        Temporary: must change
                      </span>
                    ) : (
                      <span className="px-2 py-0.5 rounded text-xs bg-emerald-100 text-emerald-800 font-medium">
                        Changed
                      </span>
                    )}
                  </td>
                  <td className="p-4 text-xs text-slate-500">
                    {u.last_login_at ? new Date(u.last_login_at).toLocaleString() : "Never"}
                  </td>
                  <td className="p-4">
                    <span
                      className={`px-2 py-0.5 rounded-full text-xs font-medium ${
                        u.is_active ? "bg-emerald-50 text-emerald-700" : "bg-red-50 text-red-700"
                      }`}
                    >
                      {u.is_active ? "Active" : "Inactive"}
                    </span>
                    {isLocked(u) && (
                      <span
                        className="ml-1.5 px-2 py-0.5 rounded-full text-xs font-medium bg-red-50 text-red-700"
                        title={`Locked until ${new Date(u.locked_until as string).toLocaleString()}`}
                      >
                        Locked
                      </span>
                    )}
                  </td>
                  <td className="p-4 text-right space-x-2 whitespace-nowrap">
                    {isLocked(u) && (
                      <button
                        onClick={() => handleUnlock(u.id, u.username)}
                        className="px-3 py-1.5 bg-slate-100 hover:bg-emerald-50 text-slate-700 hover:text-emerald-800 border border-slate-200 rounded-lg text-xs font-medium inline-flex items-center gap-1.5 transition"
                      >
                        <LockOpen className="h-3.5 w-3.5" /> Unlock account
                      </button>
                    )}
                    {u.role !== "ADMIN" && (
                      <button
                        onClick={() => handleResetPassword(u.id, u.username)}
                        className="px-3 py-1.5 bg-slate-100 hover:bg-amber-50 text-slate-700 hover:text-amber-800 border border-slate-200 rounded-lg text-xs font-medium inline-flex items-center gap-1.5 transition"
                      >
                        <KeyRound className="h-3.5 w-3.5" /> Reset password
                      </button>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </div>
      <TemporaryPasswordDialog issued={issuedPassword} onClose={() => setIssuedPassword(null)} />
    </div>
  );
};
