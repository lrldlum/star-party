type TimelineFrame = {
  id: string;
  filter: string;
  exposure_s: number;
  started_at?: string | null;
  rejected?: boolean;
  status?: string;
};

type TimelineRig = {
  id: string;
  name: string;
  status?: string;
  frames: TimelineFrame[];
  gaps?: Array<{ started_at?: string | null; ended_at?: string | null; kind?: string }>;
  pauses?: Array<{ started_at?: string | null; kind?: string; label?: string }>;
};

export type TimelinePayload = {
  empty?: boolean;
  started_at?: string | null;
  ended_at?: string | null;
  filters?: string[];
  rigs?: TimelineRig[];
  frame_count?: number;
};

const TONE: Record<string, string> = {
  L: "l", R: "r", G: "g", B: "b", Ha: "ha", HA: "ha", OIII: "oiii", SII: "sii", OSC: "osc",
};

function tone(filter: string) {
  return TONE[filter] || TONE[filter.toUpperCase()] || "other";
}

function ms(value?: string | null) {
  const stamp = value ? Date.parse(value) : Number.NaN;
  return Number.isFinite(stamp) ? stamp : null;
}

function clock(value: number) {
  return new Date(value).toLocaleTimeString([], { hour: "numeric", minute: "2-digit" });
}

export function ContributorTimeline({ data, loading }: { data: TimelinePayload | null; loading?: boolean }) {
  if (loading && !data) {
    return <section className="sb-timeline" data-testid="contributor-timeline"><p role="status">Loading the contributor timeline…</p></section>;
  }
  if (!data || data.empty || !(data.rigs || []).length) {
    return (
      <section className="sb-timeline sb-empty-card" data-testid="contributor-timeline">
        <h2>Contributor timeline</h2>
        <p>No frames yet. Exposure bars appear here as each rig sends lights.</p>
      </section>
    );
  }
  const start = ms(data.started_at) ?? Math.min(...(data.rigs || []).flatMap((rig) => rig.frames.map((frame) => ms(frame.started_at) || Date.now())));
  const end = Math.max(ms(data.ended_at) ?? start, start + 60_000);
  const span = Math.max(end - start, 60_000);
  const ticks = [0, 0.25, 0.5, 0.75, 1].map((share) => start + span * share);
  const filters = data.filters?.length ? data.filters : [...new Set((data.rigs || []).flatMap((rig) => rig.frames.map((frame) => frame.filter)))];

  return (
    <section className="sb-timeline" data-testid="contributor-timeline">
      <header>
        <h2>Contributor timeline</h2>
        <p>{data.frame_count || 0} frames · {data.rigs?.length || 0} {(data.rigs?.length || 0) === 1 ? "rig" : "rigs"}</p>
      </header>
      <div className="sb-timeline-legend" aria-label="Filter legend">
        {filters.map((filter) => <span key={filter} className={`sb-tone-${tone(filter)}`}><i />{filter}</span>)}
        <span className="sb-timeline-gap-key"><i />Gap</span>
        <span className="sb-timeline-pause-key"><i />Clouds / interruption</span>
      </div>
      <div className="sb-timeline-axis" aria-hidden="true">
        {ticks.map((tick) => <span key={tick}>{clock(tick)}</span>)}
      </div>
      <div className="sb-timeline-rows">
        {(data.rigs || []).map((rig) => (
          <article key={rig.id} className="sb-timeline-row" data-testid={`timeline-rig-${rig.name}`}>
            <header>
              <strong>{rig.name}</strong>
              <span className={`sb-status-pill sb-status-${rig.status || "idle"}`}><i aria-hidden="true" />{labelFor(rig.status)}</span>
            </header>
            <div className="sb-timeline-track">
              {(rig.gaps || []).map((gap, index) => {
                const a = ms(gap.started_at);
                const b = ms(gap.ended_at);
                if (a == null || b == null) return null;
                return <i key={`gap-${index}`} className="sb-timeline-gap" style={{ left: `${((a - start) / span) * 100}%`, width: `${Math.max(((b - a) / span) * 100, 0.6)}%` }} title="Gap" />;
              })}
              {(rig.pauses || []).map((pause, index) => {
                const a = ms(pause.started_at);
                if (a == null) return null;
                return <i key={`pause-${index}`} className="sb-timeline-pause" style={{ left: `${((a - start) / span) * 100}%` }} title={pause.label || "Interruption"} />;
              })}
              {rig.frames.map((frame) => {
                const a = ms(frame.started_at);
                if (a == null) return null;
                const width = Math.max(((Math.max(frame.exposure_s, 30) * 1000) / span) * 100, 0.8);
                return (
                  <b
                    key={frame.id}
                    className={`sb-timeline-bar sb-tone-${tone(frame.filter)}${frame.rejected ? " is-rejected" : ""}`}
                    style={{ left: `${((a - start) / span) * 100}%`, width: `${width}%` }}
                    title={`${frame.filter} · ${Math.round(frame.exposure_s)} s`}
                  />
                );
              })}
            </div>
          </article>
        ))}
      </div>
    </section>
  );
}

function labelFor(status?: string) {
  if (status === "imaging") return "Imaging";
  if (status === "uploading") return "Uploading";
  if (status === "clouds") return "Clouds";
  if (status === "offline") return "Disconnected";
  return "Idle";
}
