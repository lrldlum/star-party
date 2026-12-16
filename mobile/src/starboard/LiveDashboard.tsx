// Windows live dashboard. Three zones bound to live telemetry. Sample art is not data.
import type { ButtonHTMLAttributes, FormEvent, ReactNode } from "react";
import { useEffect, useLayoutEffect, useRef, useState } from "react";
import { Link } from "expo-router";
import type { DashboardView, RigStatus } from "../dashboardModel";
import { dashboardLayout } from "../dashboardLayout";

type ChatMessage = { id: number; body: string; display_name?: string; deleted?: boolean };

const STATUS_LABEL: Record<string, string> = {
  imaging: "Imaging",
  uploading: "Uploading",
  idle: "Idle",
  offline: "Offline",
  clouds: "Clouds",
};

export function StarboardButton({
  variant = "secondary",
  children,
  pressed,
  ...props
}: {
  variant?: "primary" | "secondary" | "quiet";
  children: ReactNode;
  pressed?: boolean;
} & ButtonHTMLAttributes<HTMLButtonElement>) {
  return (
    <button type="button" className={`sb-btn sb-btn-${variant}`} aria-pressed={pressed} {...props}>
      {children}
    </button>
  );
}

export function StatusPill({ status }: { status: RigStatus | string }) {
  const key = STATUS_LABEL[status] ? status : "offline";
  return (
    <span className={`sb-pill sb-pill-${key}`} data-testid={`status-${key}`}>
      <i aria-hidden="true" />
      {STATUS_LABEL[key] || "Offline"}
    </span>
  );
}

export function MetricTile({ label, value, detail }: { label: string; value: string; detail?: string }) {
  return (
    <article className="sb-metric">
      <h3>{label}</h3>
      <p>{value}</p>
      {detail ? <span>{detail}</span> : null}
    </article>
  );
}

export function FilterProgress({ name, hours, frames, share }: { name: string; hours: string; frames: number; share: number }) {
  const width = `${Math.max(4, Math.round(share * 100))}%`;
  return (
    <div className="sb-filter">
      <div><strong>{name}</strong><span>{hours} · {frames} frames</span></div>
      <div className="sb-filter-track" aria-hidden="true"><i style={{ width }} /></div>
    </div>
  );
}

export function RigRow({ name, host, status, filter, exposure, accepted, rejected, hours }: {
  name: string;
  host?: boolean;
  status: string;
  filter: string;
  exposure: string;
  accepted: number;
  rejected: number;
  hours: string;
}) {
  return (
    <article className="sb-rig" data-testid={`rig-${name}`}>
      <header>
        <strong>{name}</strong>
        {host ? <span className="sb-rig-host">Host</span> : null}
        <StatusPill status={status} />
      </header>
      <p>{filter} · {exposure} · {hours} h accepted</p>
      <p>{accepted} accepted · {rejected} rejected</p>
    </article>
  );
}

export function ImageViewport({ url, error, onLoad, shellFit }: { url: string | null; error: string; onLoad?: (width: number, height: number) => void; shellFit?: boolean }) {
  const frame = useRef<HTMLDivElement>(null);
  const [mode, setMode] = useState<"fit" | "native" | "zoom">("fit");
  const [zoom, setZoom] = useState(1);
  const [full, setFull] = useState(false);
  useEffect(() => {
    const sync = () => setFull(document.fullscreenElement === frame.current);
    document.addEventListener("fullscreenchange", sync);
    return () => document.removeEventListener("fullscreenchange", sync);
  }, []);
  useLayoutEffect(() => {
    const node = frame.current;
    if (!node) return;
    if (!shellFit) {
      node.style.height = "";
      return;
    }
    const apply = () => {
      const shell = node.closest("[data-testid=desktop-shell]") as HTMLElement | null;
      const shellBottom = shell ? shell.getBoundingClientRect().bottom : window.innerHeight;
      const visibleBottom = Math.min(shellBottom, window.innerHeight);
      const available = Math.floor(visibleBottom - node.getBoundingClientRect().top - 2);
      const img = node.querySelector("img");
      const width = node.clientWidth || 1;
      const aspectFit = img && img.naturalWidth > 0 ? Math.floor(width * (img.naturalHeight / img.naturalWidth)) : available;
      const height = Math.max(1, Math.min(Math.max(available, 1), aspectFit));
      if (Math.abs(node.getBoundingClientRect().height - height) > 1) node.style.height = `${height}px`;
    };
    apply();
    const shell = node.closest("[data-testid=desktop-shell]");
    const observer = new ResizeObserver(apply);
    if (shell) observer.observe(shell);
    node.addEventListener("load", apply, true);
    window.addEventListener("resize", apply);
    return () => {
      observer.disconnect();
      node.removeEventListener("load", apply, true);
      window.removeEventListener("resize", apply);
    };
  }, [shellFit, url]);

  function fit() {
    setMode("fit");
    setZoom(1);
  }
  function native() {
    setMode("native");
    setZoom(1);
  }
  function zoomIn() {
    setMode("zoom");
    setZoom((value) => Math.min(8, value * 1.25));
  }
  async function fullscreen() {
    const node = frame.current;
    if (!node) return;
    if (document.fullscreenElement) await document.exitFullscreen();
    else await node.requestFullscreen();
  }

  return (
    <section className="sb-dash-zone sb-dash-image" data-testid="dash-zone-image">
      <div className="sb-dash-zone-head">
        <h2>Live stack</h2>
        <div className="sb-dash-tools">
          <StarboardButton variant="quiet" pressed={mode === "fit"} onClick={fit}>Fit</StarboardButton>
          <StarboardButton variant="quiet" pressed={mode === "native"} onClick={native}>1:1</StarboardButton>
          <StarboardButton variant="quiet" pressed={mode === "zoom"} onClick={zoomIn}>Zoom</StarboardButton>
          <StarboardButton variant="quiet" pressed={full} onClick={() => void fullscreen()}>Fullscreen</StarboardButton>
        </div>
      </div>
      <div ref={frame} className={`sb-viewport sb-viewport-${mode}`} data-testid="live-stage">
        {url ? (
          <img
            src={url}
            alt="Live stack"
            data-testid="live-image"
            style={mode === "zoom" ? { transform: `scale(${zoom})` } : undefined}
            onLoad={(event) => onLoad?.(event.currentTarget.naturalWidth || 1, event.currentTarget.naturalHeight || 1)}
          />
        ) : <p role={error ? "alert" : undefined}>{error || "Waiting for the first preview."}</p>}
      </div>
    </section>
  );
}

export function LiveDashboard({
  view, loading, error, imageUrl, live, width, chatOpen, chat, draft, setDraft, send, onChatFocus,
}: {
  view: DashboardView;
  loading: boolean;
  error: string;
  imageUrl: string | null;
  live: boolean;
  width: number;
  chatOpen: boolean;
  chat: ChatMessage[];
  draft: string;
  setDraft: (value: string) => void;
  send: (event: FormEvent) => void;
  onChatFocus?: () => void;
}) {
  const layout = dashboardLayout(width, chatOpen);
  return (
    <div className="sb-dash" data-testid="live-dashboard" data-layout={layout.stacked ? "stack" : "columns"} data-chat={layout.chat} style={layout.chat === "dock" ? { gridTemplateColumns: `minmax(0, 1fr) ${layout.chatWidth}px` } : undefined}>
      <div className="sb-dash-main">
        <header className="sb-dash-head">
          <div>
            <h2>{view.name} {live ? <span className="sb-live-pill" data-testid="dash-live">Live</span> : null}</h2>
            <p data-testid="dash-target">{loading ? "Loading the live session." : view.title}</p>
          </div>
          <MetricTile label="Integration" value={loading ? "…" : view.integration} detail={loading ? undefined : `${view.accepted} accepted · ${view.rejected} rejected`} />
        </header>
        <div className="sb-dash-zones">
          <ImageViewport url={imageUrl} error={error} shellFit={layout.stacked} />
          <section className="sb-dash-zone" data-testid="dash-zone-filters">
            <h2>Integration by filter</h2>
            {loading ? <p>Loading session stats.</p> : (
              <>
                <div className="sb-dash-metrics">
                  <MetricTile label="Accept rate" value={view.accept} />
                  <MetricTile label="Array" value={view.onlineLabel} detail={view.countsLabel} />
                  <MetricTile label="Storage" value={view.storage.line || "—"} />
                </div>
                {view.filters.length ? (
                  <div className="sb-filters">
                    {view.filters.map((row) => (
                      <FilterProgress key={row.name} name={row.name} hours={row.hours} frames={row.frames} share={row.share} />
                    ))}
                  </div>
                ) : <p>No filter totals yet.</p>}
              </>
            )}
          </section>
          <section className="sb-dash-zone" data-testid="dash-zone-rigs">
            <h2>Contributors</h2>
            {loading ? <p>Loading contributors.</p> : view.empty ? <p>Waiting for the first sub.</p> : view.rigs.map((rig) => (
              <RigRow key={rig.id || rig.name} name={rig.name} host={rig.host} status={rig.status} filter={rig.filter} exposure={rig.exposure} accepted={rig.accepted} rejected={rig.rejected} hours={rig.hoursAcc} />
            ))}
          </section>
        </div>
        <div className="sb-dash-actions">
          <Link className="sb-btn sb-btn-primary" href="/asiair">Add subs</Link>
        </div>
      </div>
      {layout.chat === "dock" && (
        <ChatDock messages={chat} draft={draft} setDraft={setDraft} send={send} onFocus={onChatFocus} />
      )}
      {layout.chat === "drawer" && (
        <div className="sb-dash-drawer" data-testid="dash-chat-drawer">
          <ChatDock messages={chat} draft={draft} setDraft={setDraft} send={send} onFocus={onChatFocus} />
        </div>
      )}
    </div>
  );
}

function ChatDock({ messages, draft, setDraft, send, onFocus }: {
  messages: ChatMessage[];
  draft: string;
  setDraft: (value: string) => void;
  send: (event: FormEvent) => void;
  onFocus?: () => void;
}) {
  return (
    <aside className="sb-live-chat sb-dash-chat" data-testid="live-chat">
      <h2>Chat</h2>
      <ul>{messages.map((message) => <li key={message.id}><strong>{message.display_name || "Member"}</strong> {message.deleted ? "Removed" : message.body}</li>)}</ul>
      <form onSubmit={send}>
        <label htmlFor="sb-chat">Message</label>
        <input id="sb-chat" value={draft} onChange={(event) => setDraft(event.target.value)} onFocus={onFocus} />
        <button className="sb-btn sb-btn-primary" type="submit" data-testid="live-chat-send">Send</button>
      </form>
    </aside>
  );
}
