import { Link } from "expo-router";
import { useCallback, useEffect, useState } from "react";
import { api } from "./api";
import type { PartySummary, PartyVisibility } from "./parties";
import { assetRoot, targetArtwork } from "./starboardCatalog";

export type JoinStatus = "active" | "pending" | "denied";
export type Candidate = {
  id: number;
  name: string;
  votes: number;
  mine: boolean;
  vetoed: boolean;
  score?: { total?: number } | null;
  visibility?: { hours_above_30: number } | null;
};
export type StarboardParty = Omit<PartySummary, "nominations"> & {
  visibility: PartyVisibility;
  my_join_status: JoinStatus | null;
  join_approval: boolean;
  my_role: string | null;
  terms: {
    must_accept: boolean;
    voting_policy: string | null;
    acquisition_policy: string | null;
    export_policy: string | null;
  };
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
  return error instanceof Error ? error.message : fallback;
}

export function PartyLink({ party, children }: { party: PartySummary; children: string }) {
  return <Link className="sb-button" href={party.status === "voting"
    ? { pathname: "/party/vote", params: { id: String(party.id) } }
    : { pathname: "/party/[id]", params: { id: String(party.id) } }}>{children}</Link>;
}

export function TargetIllustration({ name }: { name: string }) {
  const art = targetArtwork(name);
  return art ? <figure className="sb-target-art">
    <img src={assetRoot + art.thumbnail} alt="" />
    <figcaption>Catalog illustration</figcaption>
  </figure> : null;
}

export function usePartyResource<T>(load: () => Promise<T>, interval = 30000) {
  const [state, setState] = useState<{ data?: T; updated?: Date; error?: string }>({});
  const [revision, setRevision] = useState(0);
  const refresh = useCallback(() => setRevision((value) => value + 1), []);
  useEffect(() => {
    let current = true;
    let running = false;
    async function reload() {
      if (running) return;
      running = true;
      try {
        if (!navigator.onLine) throw new Error("You’re offline.");
        const data = await load();
        if (current && navigator.onLine) setState({ data, updated: new Date() });
      } catch (error) {
        if (current) setState((old) => ({ ...old, error: message(error, "Could not connect.") }));
      } finally {
        running = false;
      }
    }
    function offline() {
      setState((old) => ({ ...old, error: "You’re offline." }));
    }
    void reload();
    const timer = window.setInterval(reload, interval);
    window.addEventListener("online", reload);
    window.addEventListener("offline", offline);
    return () => {
      current = false;
      window.clearInterval(timer);
      window.removeEventListener("online", reload);
      window.removeEventListener("offline", offline);
    };
  }, [load, revision, interval]);
  return { ...state, refresh };
}

export function PartyResourceStatus({ updated, error, refresh }: { updated?: Date; error?: string; refresh(): void }) {
  return <div className="sb-update">
    <p role="status">{error ? `${updated ? "Showing last loaded data. " : ""}${error}`
      : updated ? `Last updated ${updated.toLocaleTimeString()}` : "Loading…"}</p>
    <button className="sb-button" type="button" onClick={refresh}>{error ? "Retry" : "Refresh"}</button>
  </div>;
}
