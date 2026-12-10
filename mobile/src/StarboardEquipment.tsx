import { Link, useFocusEffect } from "expo-router";
import { useCallback, useEffect, useState } from "react";
import { api, ApiError } from "./api";
import { listMyParties, type PartySummary } from "./parties";
import type { RigPhoto } from "./avatar";
import { RigAvatar } from "./RigAvatar";
import { fovText, rigSubtitle, type Rig } from "./rigs";

type SavedRig = Rig & { photo?: RigPhoto; blurhash?: string | null };

export function StarboardEquipment() {
  const [rigs, setRigs] = useState<SavedRig[] | null>(null);
  const [error, setError] = useState("");
  const [pending, setPending] = useState(false);
  const [remove, setRemove] = useState<number | null>(null);
  const localHost = Boolean(document.querySelector('meta[name="starparty-local-host"]'));

  const load = useCallback(async () => {
    try {
      setRigs((await api("/api/me/rigs")).rigs);
      setError("");
    } catch {
      setError("Could not load your rigs. Sign in and try again.");
    }
  }, []);
  useFocusEffect(useCallback(() => { void load(); }, [load]));

  async function change(id: number, action: "default" | "duplicate" | "delete" | "photo") {
    setPending(true);
    setError("");
    try {
      const suffix = action === "delete" ? "" : "/" + action;
      await api(`/api/me/rigs/${id}${suffix}`, { method: action === "delete" || action === "photo" ? "DELETE" : "POST" });
      setRemove(null);
      await load();
    } catch {
      setError("Could not update the rig. Try again.");
    } finally {
      setPending(false);
    }
  }

  return <main className="sb-page sb-party-page sb-equipment" data-testid="starboard-equipment">
    <header><h1>My Equipment</h1><p>Manage your imaging rigs and choose where Star Party reads your frames.</p></header>
    <div className="sb-equipment-grid">
      <section className="sb-equipment-panel" aria-labelledby="equipment-rigs">
        <div className="sb-equipment-heading">
          <h2 id="equipment-rigs">Imaging rigs</h2>
          <Link href="/profile/rig" className="sb-button sb-primary">Add rig</Link>
        </div>
        {error && <p role="alert">{error} <button className="sb-button" onClick={load}>Retry</button></p>}
        {!rigs && !error && <p role="status">Loading rigs…</p>}
        {rigs?.length === 0 && <p>Add your camera and telescope to calculate field of view and image scale.</p>}
        {rigs?.map((rig) => <article className="sb-equipment-rig" key={rig.id}>
          <div className="sb-equipment-rig-info">
            <RigAvatar name={rig.name} photo={rig.photo} blurhash={rig.blurhash} size={52} />
            <div>
              <h3>{rig.name}</h3>
              {rig.is_default && <span className="sb-equipment-active">Default rig</span>}
              <p>{rigSubtitle(rig)}</p>
              <p>{fovText(rig.computed)} · {rig.computed.image_scale_arcsec_px.toFixed(2)}″/px</p>
            </div>
          </div>
          <div className="sb-equipment-actions">
            <Link className="sb-button" aria-label={`Edit ${rig.name}`} href={{ pathname: "/profile/rig", params: { id: rig.id, from: "equipment" } }}>Edit</Link>
            <Link className="sb-button" aria-label={`Set calibration for ${rig.name}`}
              href={{ pathname: "/profile/rig", params: { id: rig.id, from: "equipment", calibration: "1" } }}>Calibration</Link>
            {!rig.is_default && <button className="sb-button" disabled={pending} onClick={() => change(rig.id, "default")}>Set default</button>}
            <button className="sb-button" disabled={pending} onClick={() => change(rig.id, "duplicate")}>Duplicate</button>
            {rig.photo && <button className="sb-button" disabled={pending} onClick={() => change(rig.id, "photo")}>Remove photo</button>}
            <button className="sb-button" disabled={pending} onClick={() => setRemove(rig.id)}>Delete</button>
          </div>
          {remove === rig.id && <div className="sb-equipment-confirm">
            <p>Delete {rig.name}? Existing frames retain their rig details.</p>
            <div className="sb-equipment-actions">
              <button className="sb-button" onClick={() => setRemove(null)}>Cancel</button>
              <button className="sb-button" disabled={pending} onClick={() => change(rig.id, "delete")}>Delete rig</button>
            </div>
          </div>}
        </article>)}
      </section>
      {localHost ? <HostFolderPicker rigId={rigs?.find((rig) => rig.is_default)?.id} /> : <section className="sb-equipment-panel" aria-labelledby="equipment-asiair">
        <h2 id="equipment-asiair">ASIAIR</h2>
        <p>Star Party reads frames from your ASIAIR during the upload setup.</p>
        <Link className="sb-button" href={{ pathname: "/asiair", params: { setup: "1" } }}>Upload setup</Link>
      </section>}
    </div>
  </main>;
}

type HostStatus = {
  state: "idle" | "searching" | "connected" | "reconnecting" | "error";
  enabled: boolean;
  party_id: number | null;
  drives: { id: string; label: string }[];
  drive: string | null;
  folders: string[] | null;
  folder: string | null;
  folder_override: string | null;
  frames_pulled: number;
  frames_queued: number;
  frames_uploaded: number;
  paused: boolean;
  has_error: boolean;
};
const statusText = {
  idle: "Disconnected", searching: "Looking for ASIAIR…", connected: "Connected",
  reconnecting: "Reconnecting…", error: "Connection unavailable",
};

function HostFolderPicker({ rigId }: { rigId?: number }) {
  const [status, setStatus] = useState<HostStatus | null>(null);
  const [unavailable, setUnavailable] = useState(false);
  const [parties, setParties] = useState<PartySummary[]>([]);
  const [party, setParty] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  useEffect(() => {
    let active = true;
    let timer: ReturnType<typeof setTimeout>;
    const poll = async () => {
      try {
        const next: HostStatus = await api("/host/api/asiair/equipment", { cache: "no-store" });
        if (!active) return;
        setStatus(next);
        setUnavailable(false);
      } catch {
        if (active) setUnavailable(true);
      } finally {
        if (active) timer = setTimeout(poll, 2000);
      }
    };
    void poll();
    listMyParties().then((rows) => {
      if (active) setParties(rows.filter((p) => p.is_host && p.status === "live"));
    }).catch(() => { if (active) setError("Could not load your live parties."); });
    return () => { active = false; clearTimeout(timer); };
  }, []);

  async function change(action: "connect" | "disconnect" | "import", settings?: object) {
    setBusy(true);
    setError("");
    try {
      await api(action === "import" ? "/host/api/asiair" : `/host/api/asiair/${action}`, {
        method: action === "import" ? "PUT" : "POST",
        body: JSON.stringify(settings ?? {}),
      });
      setStatus(await api("/host/api/asiair/equipment", { cache: "no-store" }));
    } catch (err) {
      setError(action === "import" && err instanceof ApiError && err.status === 409
        ? err.message
        : action === "import" ? "Could not save the source. Try again." : "Could not change the ASIAIR connection. Try again.");
    } finally {
      setBusy(false);
    }
  }

  const activeParty = parties.find((p) => p.id === status?.party_id);
  const running = status && (status.state === "connected" || status.state === "searching" || status.state === "reconnecting");
  const canPick = !unavailable && !busy && Boolean(activeParty);
  return <section className="sb-equipment-panel" aria-labelledby="equipment-asiair">
    <div className="sb-equipment-heading">
      <h2 id="equipment-asiair">ASIAIR folder picker</h2>
      {running
        ? <button className="sb-button" disabled={busy || unavailable} onClick={() => change("disconnect")}>Disconnect</button>
        : <button className="sb-button" disabled={busy || unavailable || !status?.enabled} onClick={() => change("connect")}>Find ASIAIR</button>}
    </div>
    <p role="status">{unavailable ? "Host status unavailable." : status?.enabled === false ? "ASIAIR pulling is disabled." : status ? statusText[status.state] : "Checking connection…"}</p>
    <p>Read-only. Frames are copied from the ASIAIR to this computer.</p>
    {error && <p role="alert">{error}</p>}
    {parties.length > 0 ? <form onSubmit={(event) => {
      event.preventDefault();
      if (party) void change("import", { party_id: Number(party) });
    }}>
      <label htmlFor="equipment-party">Import into</label>
      <div className="sb-equipment-actions">
        <select id="equipment-party" value={party || String(activeParty?.id ?? "")} onChange={(event) => setParty(event.target.value)}>
          <option value="">Choose a live party</option>
          {parties.map((p) => <option key={p.id} value={p.id}>{p.name || p.target?.name || p.night_label}</option>)}
        </select>
        <button className="sb-button" disabled={!party || party === String(activeParty?.id) || busy || unavailable}>Use party</button>
      </div>
    </form> : <p>Start a live party on this computer to choose an import folder.</p>}
    {status?.state === "connected" && <>
      <label htmlFor="equipment-drive">Drive</label>
      <select id="equipment-drive" value={status.drive ?? ""} disabled={!canPick || !status.drives.length}
        onChange={(event) => change("import", { party_id: activeParty?.id, drive: event.target.value, folder: "" })}>
        <option value="">Automatic</option>
        {status.drives.map((drive) => <option key={drive.id} value={drive.id}>{drive.label}</option>)}
      </select>
      <label htmlFor="equipment-folder">Light folder</label>
      <select id="equipment-folder" value={status.folders?.includes(status.folder_override ?? "") ? status.folder_override ?? "" : ""}
        disabled={!canPick || !status.folders?.length}
        onChange={(event) => change("import", { party_id: activeParty?.id, folder: event.target.value })}>
        <option value="">Match party target</option>
        {status.folders?.map((folder) => <option key={folder} value={folder}>{folder}</option>)}
      </select>
      {status.folder && !status.folder_override && <p>Matched folder · {status.folder}</p>}
      {status.folders === null && <p role="status">Reading folders…</p>}
      {status.folders?.length === 0 && <p>No light folders found on this drive.</p>}
    </>}
    {activeParty && rigId && <div className="sb-equipment-actions">
      <Link className="sb-button" href={{ pathname: "/profile/rig", params: { id: rigId, from: "equipment", calibration: "1" } }}>
        Calibration for this session
      </Link>
    </div>}
    {status && <div className="sb-equipment-transfer">
      <h3>Transfers</h3>
      <p>{status.frames_pulled} copied · {status.frames_queued} queued · {status.frames_uploaded} sent</p>
      {status.paused && <p>Transfer paused.</p>}
      {status.has_error && <p>Connection or transfer needs attention.</p>}
    </div>}
  </section>;
}
