// Full-bleed Theater Live View: pure state, shortcuts, and theme tokens.
// React wiring lives in useTheaterMode.ts; the overlay lives in TheaterLiveView.tsx.
// Visual skinning later swaps --sp-theater-* values without changing this plumbing.

export const HUD_FADE_MS = 3000;
export const THEATER_Z = 35;
export const MORE_PANEL_Z = 30;
export const CONFIRM_DIALOG_Z = 40;
export const THEATER_STYLE_ID = "sp-theater-style";

export type TheaterSnapshot = {
  active: boolean;
  hudVisible: boolean;
  hudPinned: boolean;
};

export type TheaterKeyLike = {
  key: string;
  target?: unknown;
  metaKey?: boolean;
  ctrlKey?: boolean;
  altKey?: boolean;
};

export type TheaterAction = "toggle" | "exit" | "hud" | null;

export const THEATER_DAY_TOKENS = {
  "--sp-theater-bg": "#03060a",
  "--sp-theater-hud-bg": "rgba(16,18,24,0.52)",
  "--sp-theater-hud-ink": "#F5F5F7",
  "--sp-theater-hud-muted": "#A1A1A6",
  "--sp-theater-hud-line": "rgba(255,255,255,0.09)",
  "--sp-theater-live": "#FF453A",
  "--sp-theater-live-ink": "#FF6961",
  "--sp-theater-accent": "#F2A65E",
  "--sp-theater-fade-ms": "280ms",
  "--sp-theater-z": "35",
  "--sp-theater-hud-radius": "12px",
  "--sp-theater-hit": "28px",
} as const;

export const THEATER_NIGHT_TOKENS = {
  "--sp-theater-bg": "#000000",
  "--sp-theater-hud-bg": "rgba(0,0,0,0.78)",
  "--sp-theater-hud-ink": "#FF0000",
  "--sp-theater-hud-muted": "#C40000",
  "--sp-theater-hud-line": "rgba(255,0,0,0.28)",
  "--sp-theater-live": "#FF0000",
  "--sp-theater-live-ink": "#FF0000",
  "--sp-theater-accent": "#FF0000",
  "--sp-theater-fade-ms": "280ms",
  "--sp-theater-z": "35",
  "--sp-theater-hud-radius": "12px",
  "--sp-theater-hit": "28px",
} as const;

export type TheaterTokenName = keyof typeof THEATER_DAY_TOKENS;

function tokenBlock(tokens: Record<string, string>): string {
  return Object.entries(tokens).map(([key, value]) => `${key}:${value}`).join(";");
}

/** Injected on web so Theater Mode works even when starboard.css is not loaded. */
export const THEATER_CSS = [
  `:root{${tokenBlock(THEATER_DAY_TOKENS)}}`,
  `html.night{${tokenBlock(THEATER_NIGHT_TOKENS)}}`,
  ".sp-theater{position:fixed;inset:0;z-index:var(--sp-theater-z,35);background:var(--sp-theater-bg,#02050A);color:var(--sp-theater-hud-ink,#F4F6FB);overflow:hidden}",
  ".sp-theater-hud{transition:opacity var(--sp-theater-fade-ms,280ms) ease;}",
  ".sp-theater-hud[data-hidden='1']{opacity:0;pointer-events:none}",
  "html.night.canvas-color [data-testid=theater-live],html.night.canvas-color [data-testid=theater-live-image]{filter:none!important}",
  "html.night.canvas-color [data-testid=theater-live] img,html.night.canvas-color [data-testid=theater-live-image] img{filter:none!important}",
].join("");

export function tokensForTheater(night: boolean): typeof THEATER_DAY_TOKENS | typeof THEATER_NIGHT_TOKENS {
  return night ? THEATER_NIGHT_TOKENS : THEATER_DAY_TOKENS;
}

export function theaterToken(name: TheaterTokenName, night = false, root?: { style?: unknown } | null): string {
  const fallback = tokensForTheater(night)[name];
  try {
    const doc = (globalThis as { document?: { documentElement?: Element; defaultView?: { getComputedStyle?: (el: Element) => { getPropertyValue(n: string): string } } } }).document;
    const el = (root as Element | undefined) ?? doc?.documentElement;
    const view = doc?.defaultView;
    if (el && view?.getComputedStyle) {
      const value = view.getComputedStyle(el).getPropertyValue(name).trim();
      if (value) return value;
    }
  } catch { /* native or no DOM */ }
  return fallback;
}

export function isTypingTarget(target: unknown): boolean {
  if (!target || typeof target !== "object") return false;
  const el = target as {
    tagName?: string;
    isContentEditable?: boolean;
    getAttribute?: (name: string) => string | null;
    closest?: (selector: string) => unknown;
  };
  const tag = String(el.tagName || "").toLowerCase();
  if (tag === "input" || tag === "textarea" || tag === "select") return true;
  if (el.isContentEditable) return true;
  const role = el.getAttribute?.("role");
  if (role === "textbox" || role === "searchbox") return true;
  try {
    if (typeof el.closest === "function" && el.closest("input, textarea, select, [contenteditable='true'], [role='textbox']")) return true;
  } catch { /* ignore */ }
  return false;
}

export function theaterShortcut(event: TheaterKeyLike, active: boolean): TheaterAction {
  if (event.metaKey || event.ctrlKey || event.altKey) return null;
  if (isTypingTarget(event.target)) return null;
  const key = event.key;
  if (key === "t" || key === "T" || key === "f" || key === "F") return "toggle";
  if (!active) return null;
  if (key === "Escape") return "exit";
  if (key === " " || key === "Spacebar" || key === "Space") return "hud";
  return null;
}

type TimerHandle = unknown;

export type TheaterController = {
  snapshot(): TheaterSnapshot;
  enter(): TheaterSnapshot;
  exit(): TheaterSnapshot;
  toggle(): TheaterSnapshot;
  activity(): TheaterSnapshot;
  toggleHudPin(): TheaterSnapshot;
  setHudPinned(pinned: boolean): TheaterSnapshot;
  handleKey(event: TheaterKeyLike): TheaterAction;
  dispose(): void;
};

export function createTheaterController(opts: {
  fadeMs?: number;
  schedule?: (fn: () => void, ms: number) => TimerHandle;
  cancel?: (id: TimerHandle) => void;
  onChange?: (state: TheaterSnapshot) => void;
} = {}): TheaterController {
  const fadeMs = opts.fadeMs ?? HUD_FADE_MS;
  const schedule = opts.schedule ?? ((fn, ms) => setTimeout(fn, ms));
  const cancel = opts.cancel ?? ((id) => clearTimeout(id as ReturnType<typeof setTimeout>));
  let state: TheaterSnapshot = { active: false, hudVisible: true, hudPinned: false };
  let timer: TimerHandle | null = null;

  const emit = () => {
    opts.onChange?.({ ...state });
    return { ...state };
  };

  const clearFade = () => {
    if (timer != null) {
      cancel(timer);
      timer = null;
    }
  };

  const armFade = () => {
    clearFade();
    if (!state.active || state.hudPinned || !state.hudVisible) return;
    timer = schedule(() => {
      timer = null;
      if (!state.active || state.hudPinned) return;
      state = { ...state, hudVisible: false };
      emit();
    }, fadeMs);
  };

  const enter = () => {
    state = { active: true, hudVisible: true, hudPinned: false };
    armFade();
    return emit();
  };

  const exit = () => {
    clearFade();
    state = { active: false, hudVisible: true, hudPinned: false };
    return emit();
  };

  return {
    snapshot: () => ({ ...state }),
    enter,
    exit,
    toggle: () => (state.active ? exit() : enter()),
    activity: () => {
      if (!state.active) return { ...state };
      if (!state.hudVisible) state = { ...state, hudVisible: true };
      armFade();
      return emit();
    },
    toggleHudPin: () => {
      if (!state.active) return { ...state };
      if (state.hudPinned) {
        state = { ...state, hudPinned: false, hudVisible: true };
        armFade();
      } else {
        clearFade();
        state = { ...state, hudPinned: true, hudVisible: true };
      }
      return emit();
    },
    setHudPinned: (pinned: boolean) => {
      if (!state.active) return { ...state };
      if (pinned) {
        clearFade();
        state = { ...state, hudPinned: true, hudVisible: true };
      } else {
        state = { ...state, hudPinned: false, hudVisible: true };
        armFade();
      }
      return emit();
    },
    handleKey: (event) => {
      const action = theaterShortcut(event, state.active);
      if (action === "toggle") {
        if (state.active) exit();
        else enter();
      } else if (action === "exit") exit();
      else if (action === "hud") {
        if (!state.hudVisible) {
          state = { ...state, hudVisible: true };
          armFade();
          emit();
        } else {
          if (state.hudPinned) {
            state = { ...state, hudPinned: false, hudVisible: true };
            armFade();
            emit();
          } else {
            clearFade();
            state = { ...state, hudPinned: true, hudVisible: true };
            emit();
          }
        }
      } else if (state.active) {
        if (!state.hudVisible) state = { ...state, hudVisible: true };
        armFade();
        emit();
      }
      return action;
    },
    dispose: () => clearFade(),
  };
}

export function ensureTheaterCss(doc: {
  getElementById?(id: string): unknown;
  createElement?(tag: string): { id: string; textContent: string | null };
  head?: { appendChild(node: unknown): unknown };
} | null | undefined): void {
  if (!doc?.createElement || !doc.head) return;
  try {
    if (doc.getElementById?.(THEATER_STYLE_ID)) return;
    const style = doc.createElement("style");
    style.id = THEATER_STYLE_ID;
    style.textContent = THEATER_CSS;
    doc.head.appendChild(style);
  } catch { /* no DOM */ }
}
