// Host sliders on the desktop Live room. Participants see a read-only chip.
// The numbers change the live preview only. Labels update at once; the render waits.
import { useEffect, useMemo, useRef, useState } from "react";
import { api } from "./api";
import {
  LOOK_SLIDERS, chipText, cloneLook, createDebounce, sliderValue, withSlider,
  type DisplayLook, type SliderSpec,
} from "./stackLook";

type Props = {
  stackId: string | null;
  canEdit: boolean;
  initial?: DisplayLook | null;
  onPreview?: (url: string | null) => void;
  closeSignal?: number;
};

export function StarboardLook({ stackId, canEdit, initial, onPreview, closeSignal = 0 }: Props) {
  const [look, setLook] = useState<DisplayLook>(initial ? cloneLook(initial) : cloneLook());
  const [open, setOpen] = useState(false);
  const [busy, setBusy] = useState("");
  const debounce = useMemo(() => createDebounce(400), []);
  const generation = useRef(0);

  useEffect(() => {
    if (initial) setLook(cloneLook(initial));
  }, [initial]);
  useEffect(() => {
    if (closeSignal) setOpen(false);
  }, [closeSignal]);
  useEffect(() => () => debounce.cancel(), [debounce]);

  function push(next: DisplayLook, immediate = false) {
    if (!stackId || !canEdit) return;
    const run = () => {
      const ticket = ++generation.current;
      setBusy("Rendering preview…");
      const body = JSON.stringify(next);
      api(`/api/stacks/${stackId}/display-look`, { method: "PUT", body })
        .then((saved) => {
          if (ticket !== generation.current) return;
          if (saved?.display_look) setLook(saved.display_look);
          if (saved?.preview_url) onPreview?.(saved.preview_url);
          setBusy("");
        })
        .catch(() => { if (ticket === generation.current) setBusy(""); });
    };
    if (immediate) debounce.flush(run);
    else debounce.push(run);
  }

  function change(spec: SliderSpec, value: number) {
    const next = withSlider(look, spec, value);
    setLook(next);
    push(next);
  }

  async function reset() {
    if (!stackId || !canEdit) return;
    debounce.cancel();
    setLook(cloneLook());
    setBusy("Resetting…");
    try {
      const saved = await api(`/api/stacks/${stackId}/display-look/reset`, { method: "POST" });
      if (saved?.display_look) setLook(saved.display_look);
      if (saved?.preview_url) onPreview?.(saved.preview_url);
    } finally {
      setBusy("");
    }
  }

  const chip = chipText(look);
  return (
    <section className="sb-look" data-open={open ? "true" : "false"} data-testid="stack-look">
      <div className="sb-look-head">
        {canEdit ? (
          <button type="button" className="sb-button" data-testid="stack-look-toggle" aria-expanded={open} onClick={() => setOpen(!open)}>
            {open ? "Hide look" : "Look"}
          </button>
        ) : null}
        <span className="sb-chip sb-look-chip" data-testid="stack-look-chip" title={chip}>{chip}</span>
      </div>
      {open && canEdit ? (
        <div className="sb-look-drawer" data-testid="stack-look-sliders">
          <div className="sb-look-actions">
            <strong>Look</strong>
            <button type="button" className="sb-button sb-look-close" data-testid="stack-look-close" aria-label="Close look" onClick={() => setOpen(false)}>×</button>
          </div>
          <div className="sb-look-grid">
            {LOOK_SLIDERS.map((spec) => {
              const value = sliderValue(look, spec);
              return (
                <label key={`${spec.group}.${spec.key}`}>
                  <span>{spec.label}</span>
                  <strong>{spec.format(value)}</strong>
                  <input
                    type="range"
                    min={spec.min}
                    max={spec.max}
                    step={spec.step}
                    value={value}
                    aria-label={spec.label}
                    onChange={(event) => change(spec, Number(event.target.value))}
                  />
                </label>
              );
            })}
          </div>
          <div className="sb-look-actions">
            <button type="button" className="sb-button" data-testid="stack-look-reset" onClick={() => void reset()}>Reset</button>
            <span>{busy || "Preview only. Masters stay as they are."}</span>
          </div>
        </div>
      ) : null}
    </section>
  );
}
