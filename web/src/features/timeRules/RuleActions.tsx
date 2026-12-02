import React, { useState } from "react";
import { AlertBanner, Button, DatePicker, Modal, dates, describeError, ensureOk, useDialogs, useToast } from "../../ui";
import type { TimeRule } from "./timeRules";

/** End a rule on a chosen last day (PATCH end_date), the way to stop a rule whose earlier days
 *  are in an approved payroll month. */
export const EndRuleModal: React.FC<{
  token: string | null;
  rule: TimeRule;
  onClose: () => void;
  onDone: () => void;
}> = ({ token, rule, onClose, onDone }) => {
  const toast = useToast();
  const today = dates.todayIso();
  const [last, setLast] = useState(rule.start_date > today ? rule.start_date : today);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const save = async () => {
    setSaving(true);
    setError(null);
    try {
      await ensureOk(
        await fetch(`/api/v1/time-rules/${rule.id}`, {
          method: "PATCH",
          headers: { "Content-Type": "application/json", Authorization: `Bearer ${token}` },
          body: JSON.stringify({ version: rule.version, end_date: last }),
        }),
        "Could not end the rule.",
      );
      toast.success(`'${rule.name}' ends on ${dates.formatDisplayDate(last)}.`);
      onDone();
      onClose();
    } catch (e) {
      setError(describeError(e).message);
    } finally {
      setSaving(false);
    }
  };
  return (
    <Modal
      open
      onClose={onClose}
      size="sm"
      title={`End '${rule.name}'`}
      description="The rule stops after this day. Earlier days keep it."
      footer={
        <>
          <Button variant="secondary" onClick={onClose} disabled={saving}>
            Cancel
          </Button>
          <Button onClick={save} loading={saving} disabled={!last}>
            End rule
          </Button>
        </>
      }
    >
      <div className="space-y-3">
        {error && <AlertBanner tone="error">{error}</AlertBanner>}
        <DatePicker label="Last day" required value={last} min={rule.start_date} max={rule.end_date} onChange={setLast} size="lg" />
      </div>
    </Modal>
  );
};

/** Remove (deactivate) a rule over its whole range, after a confirm. */
export function useRemoveRule(token: string | null, onDone: () => void) {
  const dialogs = useDialogs();
  const toast = useToast();
  return async (rule: TimeRule) => {
    const ok = await dialogs.confirm({
      title: "Remove time rule?",
      message: `'${rule.name}' stops applying to all its dates, past ones too. To stop it from a date instead, use End.`,
      confirmLabel: "Remove",
      variant: "destructive",
    });
    if (!ok) return;
    try {
      await ensureOk(
        await fetch(`/api/v1/time-rules/${rule.id}`, { method: "DELETE", headers: { Authorization: `Bearer ${token}` } }),
        "Could not remove the rule.",
      );
      toast.success(`'${rule.name}' removed.`);
      onDone();
    } catch (e) {
      toast.error(e);
    }
  };
}
