import React, { useEffect, useMemo, useState } from "react";
import { Home } from "lucide-react";

import { Button, Modal, TextField, ensureOk, useToast } from "../../ui";
import { checkAccommodationDraft, type AccommodationDraft } from "./accommodationForm";

export interface AccommodationRecord {
  id: string;
  accommodation_code: string;
  name: string;
  address: string | null;
  rep_latitude: string | number | null;
  rep_longitude: string | number | null;
  has_boundary: boolean;
  boundary_geojson?: GeoJSON.Polygon | null;
  is_active: boolean;
  version: number;
}

const draftFrom = (acc: AccommodationRecord | null): AccommodationDraft => ({
  code: acc?.accommodation_code ?? "",
  name: acc?.name ?? "",
  address: acc?.address ?? "",
});

/**
 * New / Edit accommodation (owner, 7 Dec 2026): code, name and address. The location comes from
 * the boundary, drawn right after a create (the boundary editor has its own map and search).
 * A new code is pre-filled with the next free one and can be changed. Create and edit: Admin and
 * Engineer; deactivating stays Admin only (DEC-61) on the list.
 */
export const AccommodationFormDialog: React.FC<{
  open: boolean;
  /** null: a new accommodation. */
  accommodation: AccommodationRecord | null;
  token: string | null;
  onClose: () => void;
  onSaved: (saved: AccommodationRecord, created: boolean) => void;
}> = ({ open, accommodation, token, onClose, onSaved }) => {
  const toast = useToast();
  const mode = accommodation ? "edit" : "create";
  const [draft, setDraft] = useState<AccommodationDraft>(() => draftFrom(accommodation));
  const [touched, setTouched] = useState(false);
  const [saving, setSaving] = useState(false);

  useEffect(() => {
    if (!open) return;
    setDraft(draftFrom(accommodation));
    setTouched(false);
    if (accommodation) return;
    // Suggest the next free code (it sees inactive ones too); the field stays editable.
    let cancelled = false;
    fetch("/api/v1/accommodations/next-code", { headers: token ? { Authorization: `Bearer ${token}` } : {} })
      .then((res) => (res.ok ? res.json() : null))
      .then((body: { code?: string } | null) => {
        if (!cancelled && body?.code) setDraft((d) => (d.code ? d : { ...d, code: body.code ?? "" }));
      })
      .catch(() => undefined);
    return () => {
      cancelled = true;
    };
  }, [open, accommodation, token]);

  const errors = useMemo(() => checkAccommodationDraft(draft, mode), [draft, mode]);
  const set = (k: keyof AccommodationDraft, v: string) => setDraft((d) => ({ ...d, [k]: v }));

  const submit = async (e: React.FormEvent) => {
    e.preventDefault();
    setTouched(true);
    if (Object.keys(errors).length > 0) return;
    setSaving(true);
    try {
      const body =
        mode === "create"
          ? { accommodation_code: draft.code.trim(), name: draft.name.trim(), address: draft.address.trim() || null }
          : { name: draft.name.trim(), address: draft.address.trim() || null, version: accommodation?.version };
      const res = await fetch(mode === "create" ? "/api/v1/accommodations" : `/api/v1/accommodations/${accommodation?.id}`, {
        method: mode === "create" ? "POST" : "PATCH",
        headers: { "Content-Type": "application/json", ...(token ? { Authorization: `Bearer ${token}` } : {}) },
        body: JSON.stringify(body),
      });
      await ensureOk(res, mode === "create" ? "Could not create the accommodation." : "Could not save the accommodation.");
      const saved = (await res.json()) as AccommodationRecord;
      toast.success(mode === "create" ? `Accommodation ${saved.accommodation_code} created` : "Accommodation saved");
      onSaved(saved, mode === "create");
    } catch (err) {
      toast.error(err, mode === "create" ? "Could not create the accommodation." : "Could not save the accommodation.");
    } finally {
      setSaving(false);
    }
  };

  const err = (k: keyof AccommodationDraft) => (touched ? errors[k] : undefined);

  return (
    <Modal
      open={open}
      onClose={onClose}
      dismissible={!saving}
      size="md"
      title={
        <span className="inline-flex items-center gap-2">
          <Home className="h-5 w-5 text-indigo-600" />
          {mode === "create" ? "New accommodation" : `Edit accommodation (${accommodation?.accommodation_code})`}
        </span>
      }
      description={
        mode === "create"
          ? "Code, name and address. Next you draw its boundary on the map; its location comes from the boundary."
          : "Name and address. The code can't change; edit the boundary from the list."
      }
      footer={
        <>
          <Button onClick={onClose} disabled={saving}>
            Cancel
          </Button>
          <Button variant="primary" type="submit" form="accommodation-form" disabled={saving}>
            {saving ? "Saving…" : mode === "create" ? "Create and draw boundary" : "Save"}
          </Button>
        </>
      }
    >
      <form id="accommodation-form" onSubmit={submit} className="space-y-3" noValidate>
        <TextField
          label="Code"
          required
          value={draft.code}
          onChange={(e) => set("code", e.target.value)}
          disabled={mode === "edit"}
          hint={mode === "create" ? "The next free code is filled in; change it if you need to." : undefined}
          error={err("code")}
        />
        <TextField label="Name" required value={draft.name} onChange={(e) => set("name", e.target.value)} error={err("name")} />
        <TextField
          label="Address"
          value={draft.address}
          onChange={(e) => set("address", e.target.value)}
          placeholder="e.g. Al Quoz Industrial Area 4, Dubai"
        />
      </form>
    </Modal>
  );
};
