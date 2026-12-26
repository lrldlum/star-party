// My Equipment for the Windows desktop shell. Party uploads keep the wizard.
import { useEffect, useRef, useState } from "react";
import { api } from "../api";
import { useEcosystemLabels } from "../useEcosystem";
import { CalibrationPicker } from "../CalibrationPicker";
import { calibrationEndpoint, type Selection } from "../calibrationSelection";
import {
  BUSY_PROMPT,
  EquipmentDevice,
  EquipmentResult,
  connectUntilReady,
  equipmentIo,
  equipmentMessage,
  progressLabel,
  pullerUpdate,
  pullerLabel,
} from "./windowsEquipment";

type ViewState = {
  pill: string;
  online: boolean;
  message: string;
  detail: string;
  progress: string;
  canFix: boolean;
  devices: EquipmentDevice[];
  address: string;
  busy: boolean;
};

type Rig = {
  id: number;
  name?: string;
  is_default?: boolean;
  camera?: { model?: string };
  telescope?: { model?: string };
  mount?: { model?: string };
};

const empty: ViewState = {
  pill: "Checking…",
  online: false,
  message: "",
  detail: "",
  progress: "",
  canFix: false,
  devices: [],
  address: "",
  busy: false,
};

const KINDS = [
  { kind: "flat" as const, title: "Flats", note: "Correct dust and vignetting on the lights." },
  { kind: "dark" as const, title: "Darks", note: "Match the light exposure, gain, and temperature." },
  { kind: "bias" as const, title: "Bias", note: "Zero-second bias frames. These are not dark flats." },
  { kind: "darkflat" as const, title: "Dark Flats", note: "Dark frames matched to the flat exposure. Distinct from bias." },
];

function summary(row: Selection | undefined) {
  const meta = ((row as Selection & { metadata?: Array<Record<string, unknown>> })?.metadata || [])[0] || {};
  return {
    source: row?.source === "asiair" ? "ASIAIR" : row?.source === "local" ? "Local files" : "Auto match",
    frames: row?.files?.length ?? 0,
    exposure: meta.exptime != null ? `${meta.exptime}s` : "—",
    gain: meta.gain != null ? String(meta.gain) : "—",
    temp: meta.temp != null ? `${meta.temp}°C` : "—",
    valid: row ? (row.warnings?.length ? "Check warnings" : "Saved") : "Not saved",
  };
}

export function WindowsEquipment() {
  const gear = useEcosystemLabels();
  const [view, setView] = useState<ViewState>(empty);
  const [advanced, setAdvanced] = useState(false);
  const [rigs, setRigs] = useState<Rig[]>([]);
  const [rigId, setRigId] = useState<number | undefined>();
  const [rows, setRows] = useState<Selection[]>([]);
  const viewRef = useRef(view);
  viewRef.current = view;
  const abortRef = useRef<AbortController | null>(null);
  const remembered = useRef("");
  const connected = useRef(false);
  const io = useRef(equipmentIo()).current;

  function patch(next: Partial<ViewState>) {
    setView((cur) => ({ ...cur, ...next }));
  }

  useEffect(() => {
    let stop = false;
    io.get("").then((body) => {
      if (stop || !body.device) return;
      const host = (body as { device?: { host?: string } }).device?.host || "";
      if (!host) return;
      remembered.current = host;
      setView((cur) => ({ ...cur, address: cur.address || host }));
    }).catch(() => {});
    api("/api/me/rigs").then((body) => {
      if (stop) return;
      const list = (body?.rigs || []) as Rig[];
      setRigs(list);
      const current = list.find((row) => row.is_default) || list[0];
      if (current?.id) setRigId(current.id);
    }).catch(() => {});
    return () => { stop = true; };
  }, [io]);

  useEffect(() => {
    if (!rigId) return;
    api(calibrationEndpoint(rigId)).then((body) => setRows(body.selections || [])).catch(() => setRows([]));
  }, [rigId]);

  useEffect(() => {
    let stop = false;
    async function tick() {
      if (stop || viewRef.current.busy) return;
      try {
        const body = await io.get("/status");
        if (stop || viewRef.current.busy) return;
        const update = pullerUpdate(body);
        connected.current = update.online;
        patch(update);
      } catch {
        if (!stop && !viewRef.current.busy) patch({ pill: "Disconnected", online: false });
      }
    }
    void tick();
    const id = setInterval(() => { void tick(); }, 4000);
    return () => { stop = true; clearInterval(id); };
  }, [io]);

  async function report(error: string | undefined) {
    patch({ message: equipmentMessage(error), canFix: false });
    if (error !== "not_found" && error !== "shares") return;
    try {
      const firewall = await io.get("/firewall");
      if (firewall.error) {
        patch({ message: equipmentMessage(String(firewall.error)), canFix: firewall.error === "firewall" });
      }
    } catch { /* the first message stays */ }
  }

  function begin(action: string) {
    const controller = new AbortController();
    abortRef.current = controller;
    const started = Date.now();
    const hold = { current: false };
    patch({ busy: true, progress: action, message: "", detail: "", canFix: false });
    const id = setInterval(() => {
      if (!hold.current) patch({ progress: progressLabel(action, (Date.now() - started) / 1000) });
    }, 1000);
    return {
      signal: controller.signal,
      cancelled: () => controller.signal.aborted,
      hold,
      stop: () => {
        clearInterval(id);
        abortRef.current = null;
        patch({ busy: false, progress: "" });
      },
    };
  }

  async function cancel() {
    const controller = abortRef.current;
    controller?.abort();
    try { await io.post("/cancel", {}); } catch { /* the probe is already gone */ }
    patch({ busy: false, progress: "", message: "Cancelled." });
  }

  async function connect(address: string) {
    const run = begin("Connecting…");
    try {
      const result = await connectUntilReady(
        (value) => io.post("/connect", { address: value }, run.signal),
        address,
        {
          cancelled: run.cancelled,
          onStatus: (text) => { run.hold.current = true; patch({ progress: text, pill: "Busy" }); },
        },
      );
      if (result.cancelled) return;
      if (result.busyExhausted) {
        patch({ pill: "Busy", online: false, message: BUSY_PROMPT });
        return;
      }
      if (!result.host) {
        const label = pullerLabel({ state: connected.current ? "connected" : "idle" });
        patch({ pill: label.label, online: label.online });
        await report(result.error);
        return;
      }
      remembered.current = result.host;
      connected.current = true;
      patch({ address: result.host, pill: "Connected", online: true, message: "", devices: [] });
    } catch {
      if (run.cancelled()) return;
      patch({
        pill: connected.current ? "Connected" : "Disconnected",
        online: connected.current,
        message: "Star Party could not check the ASIAIR. Try again.",
      });
    } finally {
      run.stop();
    }
  }

  async function showPuller() {
    try {
      const body = await io.get("/status");
      const update = pullerUpdate(body);
      connected.current = update.online;
      patch(update);
    } catch { /* the last pill stays */ }
  }

  async function find() {
    const run = begin("Searching for ASIAIR…");
    patch({ devices: [] });
    try {
      const result: EquipmentResult = await io.post("/discover", {}, run.signal);
      if (run.cancelled()) return;
      const devices = result.devices || [];
      if (!devices.length) await report(result.error);
      else patch({ devices, message: "" });
      await showPuller();
    } catch {
      if (run.cancelled()) return;
      patch({ message: "Star Party could not check the ASIAIR. Try again." });
    } finally {
      run.stop();
    }
  }

  async function fixFirewall() {
    const run = begin("Updating firewall…");
    patch({ message: "Approve the Windows permission prompt to update the firewall." });
    try {
      const result = await io.post("/firewall", {}, run.signal);
      patch({
        message: result.ok
          ? "Firewall rules updated. Select Find ASIAIR to try again."
          : "Windows could not update the firewall. Administrator approval is required.",
        canFix: !result.ok,
      });
    } catch {
      if (!run.cancelled()) patch({ message: "Star Party could not check the ASIAIR. Try again.", canFix: true });
    } finally {
      run.stop();
    }
  }

  const rig = rigs.find((row) => row.id === rigId);
  const camera = rig?.camera?.model || "Camera not set";
  const scope = rig?.telescope?.model || "Telescope not set";
  const ready = [
    { ok: view.online, label: view.online ? gear.connected : gear.disconnected },
    { ok: !!rig, label: rig ? `Rig ${rig.name || "saved"}` : "No imaging rig saved" },
    { ok: rows.some((row) => row.kind === "flat"), label: rows.some((row) => row.kind === "flat") ? "Flats saved" : "Flats not saved" },
    { ok: rows.some((row) => row.kind === "darkflat" || row.kind === "bias" || row.kind === "dark"), label: "Dark, bias, or dark-flat set" },
  ];

  return (
    <main className="sb-page sb-party-page sb-wave2 sb-equipment" data-testid="windows-equipment">
      <header className="sb-wave2-head">
        <div>
          <h1>My Equipment</h1>
          <p>Connection, rig health, and the four calibration sets for this computer.</p>
        </div>
        <p className={`sb-status-pill ${view.online ? "sb-status-imaging" : "sb-status-offline"}`} data-testid="equipment-status">
          <i aria-hidden="true" />
          {view.pill}
        </p>
      </header>

      <section className="sb-rig-health" data-testid="rig-health-card">
        <div>
          <h2>{rig?.name || "Imaging rig"}</h2>
          <p>{camera} · {scope}{rig?.mount?.model ? ` · ${rig.mount.model}` : ""}</p>
          <p className="sb-party-card-meta">{view.online ? `Camera reachable through the connected ${gear.short}.` : `${gear.connect_short} to read the camera and pull frames.`}</p>
          {gear.setup_prompt ? <p className="sb-party-card-meta" data-testid="equipment-setup-prompt">{gear.setup_prompt}</p> : null}
        </div>
        <ul className="sb-ready-list">
          {ready.map((item) => (
            <li key={item.label} className={item.ok ? "is-ready" : "is-wait"}>
              <i aria-hidden="true" />
              {item.label}
            </li>
          ))}
        </ul>
        <button
          className={view.online ? "sb-button sb-secondary" : "sb-button sb-amber"}
          type="button"
          onClick={() => { void find(); }}
          disabled={view.busy}
          data-testid="equipment-find"
        >
          {gear.find /* default Find ASIAIR */}
        </button>
      </section>

      <section className="sb-equipment-connect">
        <div data-testid="equipment-devices" aria-label="Found ASIAIR devices">
          {view.devices.map((device) => (
            <div key={device.host} className="sb-device-row">
              <span>{(device.name || "ASIAIR") + " · " + device.host}</span>
              <button className="sb-button sb-secondary" type="button" onClick={() => { void connect(device.host); }} disabled={view.busy} aria-label={"Connect to " + device.host} data-testid={"equipment-connect-" + device.host}>Connect</button>
            </div>
          ))}
        </div>
        <button className="sb-button sb-quiet" type="button" onClick={() => setAdvanced((open) => !open)} disabled={view.busy} data-testid="equipment-advanced">Advanced</button>
        {advanced ? (
          <div data-testid="equipment-manual">
            <label>ASIAIR address
              <input
                value={view.address}
                onChange={(event) => patch({ address: event.target.value })}
                autoCapitalize="none"
                autoCorrect="off"
                placeholder="Device name or address"
                data-testid="equipment-address"
                disabled={view.busy}
              />
            </label>
            <button className="sb-button sb-secondary" type="button" onClick={() => { void connect(view.address); }} disabled={view.busy || !view.address.trim()} data-testid="equipment-connect">Connect</button>
          </div>
        ) : null}
        {view.progress ? <p data-testid="equipment-progress">{view.progress}</p> : null}
        {view.detail ? <p data-testid="equipment-detail">{view.detail}</p> : null}
        {view.message ? <p data-testid="equipment-message">{view.message}</p> : null}
        {view.busy ? <button className="sb-button sb-quiet" type="button" onClick={() => { void cancel(); }} data-testid="equipment-cancel">Cancel</button> : null}
        {view.canFix ? <button className="sb-button sb-secondary" type="button" onClick={() => { void fixFirewall(); }} data-testid="equipment-firewall">Allow through Windows Firewall</button> : null}
      </section>

      <section className="sb-cal-grid" aria-label="Calibration cards">
        {KINDS.map((item) => {
          const saved = rows.find((row) => row.kind === item.kind);
          const meta = summary(saved);
          return (
            <article key={item.kind} className="sb-cal-card" data-testid={`calibration-card-${item.kind}`}>
              <h2>{item.title}</h2>
              <p>{item.note}</p>
              <dl>
                <div><dt>Source</dt><dd>{meta.source}</dd></div>
                <div><dt>Frames</dt><dd>{meta.frames || "—"}</dd></div>
                <div><dt>Exposure</dt><dd>{meta.exposure}</dd></div>
                <div><dt>Gain</dt><dd>{meta.gain}</dd></div>
                <div><dt>Temperature</dt><dd>{meta.temp}</dd></div>
                <div><dt>Validity</dt><dd>{meta.valid}</dd></div>
              </dl>
            </article>
          );
        })}
      </section>

      {rigId ? <CalibrationPicker rigId={rigId} onChange={setRows} /> : <p>Save an imaging rig to set calibration sources.</p>}

      <div className="sb-save-rig" data-testid="save-rig-bar">
        <a className="sb-button sb-amber" href={rigId ? `/profile/rig?id=${rigId}` : "/profile/rig"} data-testid="save-rig">Save Rig</a>
      </div>
    </main>
  );
}
