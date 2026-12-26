// Windows Starboard recap card after Close Party.
import { useEffect, useRef, useState } from "react";
import { fetchRecapObjectUrl, saveOrShareRecap } from "./recapShare";
import { NightEmergenceExport } from "./NightEmergenceExport";

export function StarboardRecap({ partyId, closed, targetName }: { partyId: string; closed: boolean; targetName?: string | null }) {
  const [uri, setUri] = useState<string | null>(null);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [note, setNote] = useState("");
  const box = useRef<HTMLElement | null>(null);

  useEffect(() => {
    if (!closed) {
      setUri(null);
      return undefined;
    }
    let stop = false;
    let objectUrl: string | null = null;
    void fetchRecapObjectUrl(partyId).then((url) => {
      objectUrl = url;
      if (!stop) {
        setUri(url);
        setError("");
        box.current?.scrollIntoView({ behavior: "smooth", block: "nearest" });
      }
    }).catch((failure) => {
      if (!stop) setError(failure instanceof Error ? failure.message : "Could not load the recap card.");
    });
    return () => {
      stop = true;
      if (objectUrl) URL.revokeObjectURL(objectUrl);
    };
  }, [closed, partyId]);

  async function saveShare() {
    setBusy(true);
    setError("");
    setNote("");
    try {
      await saveOrShareRecap(partyId, targetName, true);
      setNote("Recap card ready to save or share.");
    } catch (failure) {
      setError(failure instanceof Error ? failure.message : "Could not save the recap card.");
    } finally {
      setBusy(false);
    }
  }

  if (!closed) return null;
  return (
    <section className="sb-recap" data-testid="party-recap-card" ref={box}>
      <h2>Party Recap Card</h2>
      <p>The final stack, integration time, and contributor credits. Save or share the PNG.</p>
      {uri ? <img src={uri} alt="Party recap card" data-testid="party-recap-image" /> : <p>Preparing the recap card…</p>}
      <button type="button" className="sb-button sb-primary" data-testid="party-recap-share" disabled={busy} onClick={() => void saveShare()}>
        {busy ? "Preparing…" : "Save / Share"}
      </button>
      {note ? <p data-testid="party-recap-note">{note}</p> : null}
      {error ? <p role="alert" data-testid="party-recap-error">{error}</p> : null}
      <NightEmergenceExport partyId={partyId} targetName={targetName} />
    </section>
  );
}
