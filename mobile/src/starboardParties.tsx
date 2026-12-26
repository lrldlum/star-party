import { Link } from "expo-router";
import { useCallback, useEffect, useState } from "react";
import { api } from "./api";
import type { FormEvent } from "react";
import type { PartySummary, PartyVisibility } from "./parties";
import { assetRoot, targetArtwork } from "./starboardCatalog";

export type JoinStatus = "active" | "pending" | "denied";
export const distanceBands = [25, 50, 100, 250, 500] as const;
export const visibilityLabels = { public: "Public", unlisted: "Unlisted", invite: "Private" } as const;

export type Candidate = {
  id: number;
  name: string;
  votes: number;
  mine: boolean;
  vetoed: boolean;
  score?: { total?: number } | null;
  visibility?: { hours_above_30: number } | null;
};
type PartyIdentity = Pick<PartySummary, "id" | "status" | "name" | "night_label" | "is_host" | "is_member" | "member_count" | "viewer_signed_in">;

export type JoinPartySummary = PartyIdentity & {
  target: { name: string } | null;
  visibility: PartyVisibility;
  my_join_status: JoinStatus | null;
  join_approval: boolean;
  my_role: string | null;
  terms: {
    must_accept: boolean;
    voting_policy: string | null;
    acquisition_policy: string | null;
    export_policy: string | null;
    session?: { starts_at?: string | null; ends_at?: string | null } | null;
  };
  session_starts_at?: string | null;
  session_ends_at?: string | null;
  rsvp_count?: number;
  my_rsvp?: boolean;
};

export type StarboardParty = Omit<PartySummary, "nominations"> & Omit<JoinPartySummary, "target"> & {
  nominations: Candidate[];
  leading_id: number | null;
  winning_nomination_id: number | null;
  vote_closes_at: string;
  rights: Partial<Record<"vote" | "nominate" | "veto" | "close_vote", boolean>> | null;
  vetoes: { nomination_id: number; reason: string }[];
};

export const partyPath = (id: string | number) => `/api/parties/${encodeURIComponent(id)}`;

export function postParty(path: string, body?: object) {
  return api(path, { method: "POST", body: body === undefined ? undefined : JSON.stringify(body) });
}

export function message(error: unknown, fallback: string) {
  return error instanceof TypeError ? "Star Party is offline or unreachable."
    : error instanceof Error ? error.message : fallback;
}

export function PartyLink({ party, children }: { party: PartyIdentity; children: string }) {
  return <Link className="sb-button" href={party.status === "voting"
    ? { pathname: "/party/vote", params: { id: String(party.id) } }
    : { pathname: "/party/[id]", params: { id: String(party.id) } }}>{children}</Link>;
}

export function TargetIllustration({ name }: { name: string }) {
  const art = targetArtwork(name);
  if (!art) {
    const label = (name || "Target").replace(/\s+/g, " ").trim();
    return <figure className="sb-target-art sb-target-placeholder" data-testid="target-placeholder">
      <span>{label.slice(0, 18)}</span>
      <figcaption>No preview photo</figcaption>
    </figure>;
  }
  return <figure className="sb-target-art">
    <img src={assetRoot + art.thumbnail} alt="" />
    <figcaption>Catalog illustration</figcaption>
  </figure>;
}

export function usePartyResource<T>(load: () => Promise<T>, interval = 30000) {
  const [state, setState] = useState<{ source?: typeof load; data?: T; updated?: Date; error?: string }>({});
  const [revision, setRevision] = useState(0);
  const refresh = useCallback(() => setRevision((value) => value + 1), []);
  useEffect(() => {
    let current = true;
    let running = false;
    async function reload() {
      if (running) return;
      running = true;
      try {
        const data = await load();
        if (current) setState({ source: load, data, updated: new Date() });
      } catch (error) {
        if (current) setState((old) => ({
          ...(old.source === load ? old : {}),
          source: load,
          error: message(error, "Could not connect."),
        }));
      } finally {
        running = false;
      }
    }
    void reload();
    const timer = window.setInterval(reload, interval);
    window.addEventListener("online", reload);
    window.addEventListener("offline", reload);
    return () => {
      current = false;
      window.clearInterval(timer);
      window.removeEventListener("online", reload);
      window.removeEventListener("offline", reload);
    };
  }, [load, revision, interval]);
  return state.source === load ? { ...state, refresh } : { refresh, data: undefined, updated: undefined, error: undefined };
}

export function PartyResourceStatus({ updated, error, refresh }: { updated?: Date; error?: string; refresh(): void }) {
  return <div className="sb-update">
    <p role="status">{error ? `${updated ? "Showing last loaded data. " : ""}${error}`
      : updated ? `Last updated ${updated.toLocaleTimeString()}` : "Loading…"}</p>
    <button className="sb-button" type="button" onClick={refresh}>{error ? "Retry" : "Refresh"}</button>
  </div>;
}

export function SaveObservingLocation({
  onSaved,
  startOpen = false,
  initialLatitude,
  initialLongitude,
  summary = "Save observing location",
  submitLabel = "Save location",
}: {
  onSaved(): void;
  startOpen?: boolean;
  initialLatitude?: number | null;
  initialLongitude?: number | null;
  summary?: string;
  submitLabel?: string;
}) {
  const [latitude, setLatitude] = useState(initialLatitude != null ? String(initialLatitude) : "");
  const [longitude, setLongitude] = useState(initialLongitude != null ? String(initialLongitude) : "");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  async function submit(event: FormEvent) {
    event.preventDefault();
    setBusy(true);
    setError("");
    try {
      await api("/api/me/location", {
        method: "PUT",
        body: JSON.stringify({ latitude: Number(latitude), longitude: Number(longitude) }),
      });
      onSaved();
    } catch (err) {
      setError(message(err, "Could not save your observing location."));
    } finally {
      setBusy(false);
    }
  }

  const form = <form onSubmit={submit}>
    <div className="sb-coordinate-row">
      <label>Latitude<input type="number" min={-90} max={90} step="any" required value={latitude} onChange={(event) => setLatitude(event.target.value)} /></label>
      <label>Longitude<input type="number" min={-180} max={180} step="any" required value={longitude} onChange={(event) => setLongitude(event.target.value)} /></label>
    </div>
    {error && <p role="alert">{error}</p>}
    <button className="sb-button" disabled={busy}>{submitLabel}</button>
  </form>;

  if (startOpen) return <div className="sb-location sb-location-open">{form}</div>;
  return <details className="sb-location">
    <summary>{summary}</summary>
    {form}
  </details>;
}
