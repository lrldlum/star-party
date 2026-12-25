// Create-party location and geographic-radius view model.
// /api/me returns latitude/longitude (and no place name). Keep those values so
// the create screen can show the saved observing site instead of a boolean.

import type { PartyVisibility } from "./parties";

export type ObservingLocation = {
  latitude: number;
  longitude: number;
  label: string | null;
};

export type LocationAccount = {
  latitude?: number | string | null;
  longitude?: number | string | null;
  location_label?: string | null;
  location_name?: string | null;
  place_name?: string | null;
};

export type SetupLoad = {
  data?: { location: ObservingLocation | null } | null;
  error?: string;
};

export type LocationSection =
  | { kind: "loading"; heading: string; detail: string }
  | { kind: "error"; heading: string; detail: string; retry: true }
  | { kind: "saved"; heading: string; detail: string; changeLabel: string }
  | { kind: "missing"; heading: string; detail: string; formOpen: true };

export type RadiusSliderState = {
  enabled: boolean;
  value: number;
  miles: number;
  label: string;
  disabledReason: string | null;
};

function finiteCoord(value: number | string | null | undefined): number | null {
  if (value == null || value === "") return null;
  const number = typeof value === "number" ? value : Number(value);
  return Number.isFinite(number) ? number : null;
}

function placeLabel(user: LocationAccount): string | null {
  for (const value of [user.location_label, user.location_name, user.place_name]) {
    if (typeof value === "string" && value.trim()) return value.trim();
  }
  return null;
}

export function observingLocationFromUser(user: LocationAccount | null | undefined): ObservingLocation | null {
  if (!user) return null;
  const latitude = finiteCoord(user.latitude);
  const longitude = finiteCoord(user.longitude);
  if (latitude == null || longitude == null) return null;
  if (latitude < -90 || latitude > 90 || longitude < -180 || longitude > 180) return null;
  return { latitude, longitude, label: placeLabel(user) };
}

export function formatCoordinate(value: number, axis: "lat" | "lon"): string {
  const hemi = axis === "lat" ? (value >= 0 ? "N" : "S") : (value >= 0 ? "E" : "W");
  return `${Math.abs(value).toFixed(4)}° ${hemi}`;
}

export function formatObservingLocation(location: ObservingLocation): string {
  const coords = `${formatCoordinate(location.latitude, "lat")}, ${formatCoordinate(location.longitude, "lon")}`;
  return location.label ? `${location.label} (${coords})` : coords;
}

export function locationSectionState(setup: SetupLoad): LocationSection {
  if (setup.error && !setup.data) {
    return {
      kind: "error",
      heading: "Observing location unavailable",
      detail: setup.error,
      retry: true,
    };
  }
  if (!setup.data) {
    return {
      kind: "loading",
      heading: "Observing location",
      detail: "Checking saved observing location…",
    };
  }
  if (setup.data.location) {
    return {
      kind: "saved",
      heading: "Saved observing location",
      detail: formatObservingLocation(setup.data.location),
      changeLabel: "Change observing location",
    };
  }
  return {
    kind: "missing",
    heading: "No observing location saved",
    detail: "Enter latitude and longitude below. A saved location is needed to set a geographic radius.",
    formOpen: true,
  };
}

export function radiusLabel(miles: number): string {
  return miles ? `${miles} mi` : "Any distance";
}

export function clampRadiusIndex(index: number, choiceCount: number): number {
  if (!Number.isFinite(index) || choiceCount <= 0) return 0;
  return Math.min(choiceCount - 1, Math.max(0, Math.trunc(index)));
}

export function radiusSliderState(opts: {
  visibility: PartyVisibility;
  setup: SetupLoad;
  radiusIndex: number;
  radiusChoices: readonly number[];
}): RadiusSliderState {
  const value = clampRadiusIndex(opts.radiusIndex, opts.radiusChoices.length);
  const miles = opts.radiusChoices[value] ?? 0;
  const disabled = (reason: string): RadiusSliderState => ({
    enabled: false,
    value: 0,
    miles: 0,
    label: radiusLabel(0),
    disabledReason: reason,
  });

  if (opts.visibility !== "public") {
    return disabled("Geographic radius applies only when visibility is Public.");
  }
  if (opts.setup.error && !opts.setup.data?.location) {
    return disabled("Could not load your saved observing location. Retry to set a geographic radius.");
  }
  if (!opts.setup.data) {
    return disabled("Checking your saved observing location…");
  }
  if (!opts.setup.data.location) {
    return disabled("Save an observing location to set a geographic radius.");
  }
  return {
    enabled: true,
    value,
    miles,
    label: radiusLabel(miles),
    disabledReason: null,
  };
}
