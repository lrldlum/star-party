// Party + its engine stack for the screens behind the live view (masters, compare, leaderboard).
import { useCallback, useEffect, useState } from "react";
import { api, getServer, getToken } from "./api";

export function usePartyStack(partyId?: string | null, pollMs = 0) {
  const [party, setParty] = useState<any>(null);
  const [server, setServer] = useState("");
  const [token, setToken] = useState<string | null>(null);
  const [error, setError] = useState("");
  const load = useCallback(async () => {
    if (!partyId) return;
    try {
      const r = await api(`/api/parties/${partyId}`);
      setParty({ ...(r.party ?? {}), viewer_id: r.viewer_id, members: r.members ?? r.party?.members ?? [] });
      setError("");
    } catch (e) { setError(e instanceof Error ? e.message : "Could not load the party."); }
  }, [partyId]);
  useEffect(() => {
    getServer().then(setServer).catch(() => {});
    getToken().then((t) => setToken(t ?? null)).catch(() => {});
    void load();
    if (!pollMs) return;
    const t = setInterval(load, pollMs);
    return () => clearInterval(t);
  }, [load, pollMs]);
  const stackId: string | null = party?.stack?.engine_stack_id ?? party?.stack?.id ?? null;
  const headers = token ? { Authorization: `Bearer ${token}` } : undefined;
  const byId: Record<string, any> = Object.fromEntries((party?.members ?? []).map((m: any) => [String(m.id), m]));
  return { party, stackId, server, headers, byId, error, reload: load };
}
