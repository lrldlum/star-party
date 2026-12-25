import { useEffect, useState } from "react";
import { api } from "./api";
import { buildButtonLabel, canBuildFinalMasters, jobBusy, jobStatusLabel, type FinalJob } from "./finalMasters";

type PartyLike = {
  id?: number | string;
  status?: string;
  state?: string;
  is_host?: boolean;
};

export function StarboardFinalMasters({ party }: { party: PartyLike | null | undefined }) {
  const partyId = party?.id;
  const show = canBuildFinalMasters(party ? { ...party, is_host: !!party.is_host } : null);
  const [job, setJob] = useState<FinalJob | null>(null);
  const [error, setError] = useState("");

  useEffect(() => {
    if (!show || partyId == null) return;
    let stop = false;
    async function load() {
      try {
        const next = await api(`/api/parties/${encodeURIComponent(String(partyId))}/final-reprocess`);
        if (!stop) {
          setJob(next);
          if (next?.state === "completed" || next?.state === "running" || next?.state === "queued") setError("");
        }
      } catch (failure) {
        if (!stop) setError(failure instanceof Error ? failure.message : "Could not read final master status.");
      }
    }
    void load();
    const timer = setInterval(() => { void load(); }, jobBusy(job?.state) ? 1000 : 4000);
    return () => { stop = true; clearInterval(timer); };
  }, [partyId, show, job?.state]);

  async function build() {
    if (partyId == null) return;
    setError("");
    try {
      const next = await api(`/api/parties/${encodeURIComponent(String(partyId))}/final-reprocess`, { method: "POST" });
      setJob(next);
    } catch (failure) {
      setError(failure instanceof Error ? failure.message : "Could not start the final reprocess.");
      try { setJob(await api(`/api/parties/${encodeURIComponent(String(partyId))}/final-reprocess`)); } catch { /* keep */ }
    }
  }

  if (!show) return null;
  const busy = jobBusy(job?.state);
  return (
    <section className="sb-empty-card sb-final-masters" data-testid="final-masters-panel">
      <h2>Final masters</h2>
      <p data-testid="final-masters-status" role="status">{jobStatusLabel(job)}</p>
      <button type="button" className="sb-button sb-primary" data-testid="build-final-masters" disabled={busy} onClick={() => void build()}>
        {buildButtonLabel(job)}
      </button>
      {error ? <p role="alert" data-testid="final-masters-error">{error}</p> : null}
    </section>
  );
}
