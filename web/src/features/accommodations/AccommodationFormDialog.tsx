import React, { useEffect, useMemo, useState } from "react";
import { Home, MapPin } from "lucide-react";

import { Button, Modal, TextField, ensureOk, useToast } from "../../ui";
import { MapContainer, PlaceSearch } from "../map/lazy";
import type { MapPort } from "../map/port";
import { checkAccommodationDraft, formatCoordinate, type AccommodationDraft } from "./accommodationForm";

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

const POINT_LAYER = "accommodation-location";

const draftFrom = (acc: AccommodationRecord | null): AccommodationDraft => ({
  code: acc?.accommodation_code ?? "",
  name: acc?.name ?? "",
  address: acc?.address ?? "",
  latitude: acc?.rep_latitude != null ? String(acc.rep_latitude) : "",
  longitude: acc?.rep_longitude != null ? String(acc.rep_longitude) : "",
});

/**
 * New / Edit accommodation (owner, 7 Dec 2026): code, name, address and a location picked on the
 * map (click) or typed. Create and edit: Admin and Engineer; deactivating stays Admin only
 * (DEC-61) on the list. After a create, the page opens the boundary editor for the new one.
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
  const [map, setMap] = useState<MapPort | null>(null);

  useEffect(() => {
    if (open) {
      setDraft(draftFrom(accommodation));
      setTouched(false);
    }
  }, [open, accommodation]);

  const check = useMemo(() => checkAccommodationDraft(draft, mode), [draft, mode]);
  const set = (k: keyof AccommodationDraft, v: string) => setDraft((d) => ({ ...d, [k]: v }));

  // Click on the map: the point becomes the location.
  useEffect(() => {
    if (!map) return;
    return map.onMapClick(([lng, lat]) =>
      setDraft((d) => ({ ...d, latitude: formatCoordinate(lat), longitude: formatCoordinate(lng) })),
    );
  }, [map]);

  // The marker follows the typed or picked location.
  const loc = check.location;
  useEffect(() => {
    if (!map) return;
    if (!loc) {
      map.removeOverlay(POINT_LAYER);
      return;
    }
    map.setPoints(
      POINT_LAYER,
      [{ type: "Feature", properties: {}, geometry: { type: "Point", coordinates: [loc.longitude, loc.latitude] } }],
      { color: "#2563eb", radius: 8, strokeColor: "#ffffff", strokeWidth: 2 },
    );
  }, [map, loc?.latitude, loc?.longitude]);

  const initialCenter: [number, number] | undefined = loc ? [loc.longitude, loc.latitude] : undefined;

  const submit = async (e: React.FormEvent) => {
    e.preventDefault();
    setTouched(true);
    if (Object.keys(check.errors).length > 0) return;
    setSaving(true);
    try {
      const location = check.location
        ? { rep_latitude: check.location.latitude, rep_longitude: check.location.longitude }
        : { rep_latitude: null, rep_longitude: null };
      const body =
        mode === "create"
          ? { accommodation_code: draft.code.trim(), name: draft.name.trim(), address: draft.address.trim() || null, ...location }
          : { name: draft.name.trim(), address: draft.address.trim() || null, ...location, version: accommodation?.version };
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

  const err = (k: keyof AccommodationDraft) => (touched ? check.errors[k] : undefined);
  // Coordinates: say what is wrong as soon as something is typed.
  const coordErr = (k: "latitude" | "longitude") =>
    touched || draft.latitude.trim() || draft.longitude.trim() ? check.errors[k] : undefined;

  return (
    <Modal
      open={open}
      onClose={onClose}
      dismissible={!saving}
      size="xl"
      title={
        <span className="inline-flex items-center gap-2">
          <Home className="h-5 w-5 text-indigo-600" />
          {mode === "create" ? "New accommodation" : `Edit accommodation (${accommodation?.accommodation_code})`}
        </span>
      }
      description={
        mode === "create"
          ? "Code, name, address and location. Next you draw its boundary."
          : "Name, address and location. The code can't change."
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
      <form id="accommodation-form" onSubmit={submit} className="grid gap-4 md:grid-cols-[18rem_1fr]" noValidate>
        <div className="space-y-3">
          <TextField
            label="Code"
            required
            value={draft.code}
            onChange={(e) => set("code", e.target.value)}
            disabled={mode === "edit"}
            placeholder="e.g. ACC-AQ4"
            error={err("code")}
          />
          <TextField label="Name" required value={draft.name} onChange={(e) => set("name", e.target.value)} error={err("name")} />
          <TextField
            label="Address"
            value={draft.address}
            onChange={(e) => set("address", e.target.value)}
            placeholder="e.g. Al Quoz Industrial Area 4, Dubai"
          />
          <div className="grid grid-cols-2 gap-2">
            <TextField
              label="Latitude"
              inputMode="decimal"
              value={draft.latitude}
              onChange={(e) => set("latitude", e.target.value)}
              placeholder="25.1234"
              error={coordErr("latitude")}
            />
            <TextField
              label="Longitude"
              inputMode="decimal"
              value={draft.longitude}
              onChange={(e) => set("longitude", e.target.value)}
              placeholder="55.1234"
              error={coordErr("longitude")}
            />
          </div>
          {check.warning && (
            <p className="text-fw-xs font-medium text-amber-700" data-testid="location-warning">
              {check.warning}
            </p>
          )}
          <p className="flex items-start gap-1 text-fw-xs text-fw-text-muted">
            <MapPin className="mt-0.5 h-3.5 w-3.5 shrink-0" aria-hidden="true" />
            Click the map to set the location, or type it. Search moves the map only.
          </p>
        </div>
        <div className="relative min-h-[320px]">
          <PlaceSearch map={map} />
          <MapContainer
            initialCenter={initialCenter}
            initialZoom={initialCenter ? 16 : 11}
            onMapReady={(m) => setMap(m)}
            onMapUnmount={() => setMap(null)}
            className="h-[380px] w-full rounded-fw-md"
          />
        </div>
      </form>
    </Modal>
  );
};
