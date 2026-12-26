import { Link, useFocusEffect, usePathname, useRouter } from "expo-router";
import { useCallback, useEffect, useRef, useState } from "react";
import type { FormEvent } from "react";
import { api, ApiError } from "./api";
import { needsOnboarding } from "./onboarding";
import { listMyParties, listOpenParties } from "./parties";
import type { PartySummary } from "./parties";
import { assetRoot, catalogArt, targetArtwork } from "./starboardCatalog";
import { webStorageKey } from "./storage/webProfile";
import {
  isWelcomeVisible,
  setWelcomeVisible,
  signupEnabled,
  subscribeWelcomeVisible,
  welcomeCopy,
  welcomeCtas,
} from "./welcome";
import { applyNightClass, readCanvasColorPref, readNightPref, webStore, writeNightPref } from "./nightTheme";
import { WELCOME_WORKS_WITH } from "./welcomeCopy";
import { NotificationPrefs } from "./NotificationPrefs";

const nav = [
  { path: "/", label: "Home", icon: "home", match: /^\/$/ },
  { path: "/party", label: "Star Parties", icon: "users", match: /^\/(party|tonight|capture)(\/|$)/ },
  { path: "/sky", label: "Sky", icon: "sky", match: /^\/(sky|sky-checker)(\/|$)/ },
  { path: "/asiair", label: "My Equipment", icon: "scope", match: /^\/(asiair|profile\/rig)(\/|$)/ },
  { path: "/library", label: "Library", icon: "library", match: /^\/(library|master)(\/|$)/ },
  { path: "/profile", label: "Profile", icon: "profile", match: /^\/profile(\/|$)/ },
  { path: "/fields", label: "Fields", icon: "fields", match: /^\/fields(\/|$)/ },
  { path: "/settings", label: "Settings", icon: "settings", match: /^\/settings(\/|$)/ },
] as const;

const icons = {
  home: "M3 11l9-8 9 8M5 10v10h5v-6h4v6h5V10",
  users: "M16 21v-2a4 4 0 0 0-4-4H8a4 4 0 0 0-4 4v2m18 0v-2a4 4 0 0 0-3-4m-2-12a4 4 0 0 1 0 8M14 7a4 4 0 1 1-8 0 4 4 0 0 1 8 0Z",
  scope: "m3 11 15-7 2 4-15 7zm9 2v3m0 0-4 5m4-5 4 5m2-18 2-1 3 6-2 1",
  library: "M4 4h5v16H4zm7 0h4v16h-4zm6 2 3-1 3 14-3 1z",
  profile: "M4 21v-2a5 5 0 0 1 5-5h6a5 5 0 0 1 5 5v2zM16 7a4 4 0 1 1-8 0 4 4 0 0 1 8 0Z",
  fields: "M3 3h18v18H3zM3 12h18M12 3v18",
  settings: "M10 3h4l.7 2.5 2.4 1.4 2.6-.7 2 3.5-1.8 1.9v2.8l1.8 1.9-2 3.5-2.6-.7-2.4 1.4-.7 2.5h-4l-.7-2.5-2.4-1.4-2.6.7-2-3.5 1.8-1.9v-2.8L2.3 9.7l2-3.5 2.6.7 2.4-1.4zM15 13a3 3 0 1 0-6 0 3 3 0 0 0 6 0Z",
  sky: "M12 3v2M12 19v2M3 12H5M19 12h2M5.6 5.6l1.4 1.4M17 17l1.4 1.4M18.4 5.6 17 7M7 17l-1.4 1.4M12 8a4 4 0 1 0 0 8 4 4 0 0 0 0-8Z",
};

function Symbol({ name }: { name: keyof typeof icons }) {
  return <svg aria-hidden="true" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.65" strokeLinecap="round" strokeLinejoin="round"><path d={icons[name]} /></svg>;
}

function Brand() {
  return (
    <div className="sb-brand">
      <svg viewBox="0 0 32 32" aria-hidden="true">
        <circle cx="16" cy="16" r="13" />
        <path d="M16 5.5 18.2 12h6.8l-5.5 4 2.1 6.5L16 18.6l-5.6 3.9 2.1-6.5-5.5-4h6.8z" />
      </svg>
      <strong>Star Party</strong>
    </div>
  );
}

export function StarboardNav() {
  const path = usePathname();
  const [welcome, setWelcome] = useState(isWelcomeVisible);
  useEffect(() => subscribeWelcomeVisible(() => setWelcome(isWelcomeVisible())), []);
  const standalone = path === "/login" || path === "/signup" || (path === "/" && welcome);
  const surface = path === "/" || path === "/login" || path === "/settings" || path === "/fields" || /^\/party\/(create|host|join|vote)$/.test(path);
  const current = nav.find((item) => item.match.test(path))?.path;
  const partyLive = /^\/party\/(?!create|host|join|vote|settings|masters|compare|leaderboard|score)[^/]+$/.test(path);
  if (partyLive && !standalone) {
    const top = [
      { path: "/", label: "Home", icon: "home" as const },
      { path: "/party", label: "Star Parties", icon: "users" as const },
      { path: "/sky", label: "Sky", icon: "sky" as const },
      { path: "/asiair", label: "Equipment", icon: "scope" as const },
      { path: "/library", label: "Library", icon: "library" as const },
      { path: "/fields", label: "Fields", icon: "fields" as const },
    ];
    return (
      <header className="sb-topnav" data-testid="desktop-topnav">
        <Brand />
        <nav className="sb-topnav-items" aria-label="Star Party">
          {top.map((item) => (
            <Link key={item.path} href={item.path} asChild>
              <a aria-current={item.path === "/party" ? "page" : undefined}><Symbol name={item.icon} /><span>{item.label}</span></a>
            </Link>
          ))}
        </nav>
        <NightHeaderToggle />
        <Link href="/profile" asChild>
          <a className="sb-avatar" aria-label="Profile"><Symbol name="profile" /></a>
        </Link>
      </header>
    );
  }
  return (
    <>
      {surface && <span className="sb-active-surface" hidden />}
      {!standalone && (
        <nav className="sb-nav" data-testid="desktop-sidebar" aria-label="Star Party">
          <Brand />
          {nav.map((item) => (
            <Link key={item.path} href={item.path} asChild>
              <a aria-current={current === item.path ? "page" : undefined}><Symbol name={item.icon} /><span>{item.label}</span></a>
            </Link>
          ))}
          <NightHeaderToggle />
        </nav>
      )}
    </>
  );
}

function useNightMode() {
  const [night, setNight] = useState(() => document.documentElement.classList.contains("night"));
  useEffect(() => {
    const root = document.documentElement;
    const observer = new MutationObserver(() => setNight(root.classList.contains("night")));
    observer.observe(root, { attributes: true, attributeFilter: ["class"] });
    return () => observer.disconnect();
  }, []);
  return night;
}

function NightHeaderToggle() {
  const night = useNightMode();
  function toggle() {
    const next = !night;
    writeNightPref(webStore(), next);
    applyNightClass(document.documentElement, next, readCanvasColorPref(webStore()));
  }
  return (
    <button className="sb-button sb-night-toggle" type="button" data-testid="night-mode-toggle" aria-pressed={night} onClick={toggle}>
      {night ? "Red-light on" : "Red-light"}
    </button>
  );
}

function LoginMedia() {
  const night = useNightMode();
  const video = useRef<HTMLVideoElement>(null);
  const [playing, setPlaying] = useState(false);
  useEffect(() => {
    const media = matchMedia("(prefers-reduced-motion: reduce), (max-width: 540px)");
    const update = () => {
      const player = video.current;
      if (!player) return;
      if (night || media.matches) player.pause();
      else void player.play().catch(() => {});
    };
    update();
    media.addEventListener("change", update);
    return () => media.removeEventListener("change", update);
  }, [night]);
  return <div className="sb-login-media" aria-hidden="true">
    <img src={assetRoot + "M51_wide.jpg"} alt="" />
    <video ref={video} src={assetRoot + "login.mp4"} muted loop playsInline preload="none"
      className={playing ? "sb-playing" : undefined} onPlaying={() => setPlaying(true)} onError={() => setPlaying(false)} />
  </div>;
}

export function StarboardLogin({ email, password, setEmail, setPassword, busy, error, submit }: {
  email: string; password: string; setEmail(value: string): void; setPassword(value: string): void;
  busy: boolean; error: string; submit(): Promise<boolean>;
}) {
  const [visible, setVisible] = useState(false);
  const canSignUp = signupEnabled({ localHost: Boolean(document.querySelector('meta[name="starparty-local-host"]')) });
  const router = useRouter();
  const [remember, setRemember] = useState(false);
  const [recovery, setRecovery] = useState(false);
  const rememberKey = webStorageKey("starboard-remembered-email");
  useEffect(() => {
    try {
      const saved = localStorage.getItem(rememberKey);
      if (saved) { setEmail(saved); setRemember(true); }
    } catch { /* preferences are optional */ }
  }, [rememberKey, setEmail]);
  async function onSubmit(event: FormEvent) {
    event.preventDefault();
    if (busy || !await submit()) return;
    try {
      if (remember) localStorage.setItem(rememberKey, email.trim());
      else localStorage.removeItem(rememberKey);
    } catch { /* preferences are optional */ }
  }
  return (
    <main className="sb-page sb-login" data-testid="login">
      <LoginMedia />
      <div className="sb-login-copy">
        <button className="sb-browse sb-login-back" type="button" data-testid="login-back" onClick={() => (router.canGoBack() ? router.back() : router.replace("/"))}>Back</button>
        <Brand />
        <p>Collaborative astrophotography</p>
        <p className="sb-works-with" data-testid="welcome-works-with">{WELCOME_WORKS_WITH}</p>
        <h1>{welcomeCopy.title}</h1>
        <form onSubmit={onSubmit}>
          <label htmlFor="sb-email">Email</label>
          <input id="sb-email" data-testid="login-email" type="email" autoComplete="username" value={email} onChange={(e) => setEmail(e.target.value)} required />
          <label htmlFor="sb-password">Password</label>
          <div className="sb-password">
            <input id="sb-password" data-testid="login-password" type={visible ? "text" : "password"} autoComplete="current-password" value={password} onChange={(e) => setPassword(e.target.value)} required />
            <button type="button" onClick={() => setVisible(!visible)} aria-controls="sb-password">{visible ? "Hide" : "Show"}</button>
          </div>
          <div className="sb-login-options">
            <label title="Remember your email on this device"><input type="checkbox" checked={remember} onChange={(e) => setRemember(e.target.checked)} aria-describedby="sb-remember-help" /> Remember me</label>
            <span id="sb-remember-help" hidden>Remember your email on this device.</span>
            <button className="sb-browse" type="button" aria-expanded={recovery} aria-controls="sb-recovery" onClick={() => setRecovery(!recovery)}>Forgot password?</button>
          </div>
          <p id="sb-recovery" hidden={!recovery}>Contact your Star Party administrator for account recovery.</p>
          {error && <p role="alert" data-testid="login-error">{error}</p>}
          <button className="sb-button sb-primary" data-testid="login-submit" disabled={busy}>{busy ? "Signing in…" : "Log In"}</button>
          {canSignUp && <Link href="/signup" asChild><a className="sb-button">Create an Account</a></Link>}
          <Link href="/party" asChild><a className="sb-browse">Browse Star Parties</a></Link>
        </form>
      </div>
      <p className="sb-media-label">M51 · Simulated stacking illustration</p>
    </main>
  );
}

type HomeData = { name: string; parties: PartySummary[]; resume?: PartySummary; updatedAt: Date };

function localHostWindow(): boolean {
  try { return Boolean(document.querySelector('meta[name="starparty-local-host"]')); } catch { return false; }
}

export function StarboardWelcome() {
  const canSignUp = signupEnabled({ localHost: localHostWindow() });
  const ctas = welcomeCtas(canSignUp);
  useEffect(() => {
    setWelcomeVisible(true);
    return () => setWelcomeVisible(false);
  }, []);
  return (
    <main className="sb-page sb-login sb-welcome" data-testid="welcome">
      <LoginMedia />
      <div className="sb-login-copy">
        <Brand />
        <p>{welcomeCopy.kicker}</p>
        <h1>{welcomeCopy.title}</h1>
        <p className="sb-welcome-lede">{welcomeCopy.lede}</p>
        <ul className="sb-welcome-features" data-testid="welcome-features">
          {welcomeCopy.features.map((feature) => (
            <li key={feature.id} data-testid={`welcome-feature-${feature.id}`}>
              <strong>{feature.title}</strong>
              <span>{feature.body}</span>
            </li>
          ))}
        </ul>
        <div className="sb-welcome-actions">
          <Link href={ctas.signIn.href as "/login"} asChild>
            <a className="sb-button sb-primary" data-testid={ctas.signIn.testID}>{ctas.signIn.title}</a>
          </Link>
          {ctas.createAccount ? (
            <Link href={ctas.createAccount.href as "/signup"} asChild>
              <a className="sb-button" data-testid={ctas.createAccount.testID}>{ctas.createAccount.title}</a>
            </Link>
          ) : null}
          <Link href={ctas.browse.href as "/party"} asChild>
            <a className="sb-browse" data-testid={ctas.browse.testID}>{ctas.browse.title}</a>
          </Link>
        </div>
      </div>
      <p className="sb-media-label">M51 · Simulated stacking illustration</p>
    </main>
  );
}

export function StarboardEntry() {
  const [ready, setReady] = useState(false);
  const [authed, setAuthed] = useState(false);
  const onSignedOut = useCallback(() => setAuthed(false), []);
  useEffect(() => {
    let cancelled = false;
    api("/api/me")
      .then(() => { if (!cancelled) { setAuthed(true); setReady(true); } })
      .catch((failure) => {
        if (cancelled) return;
        setAuthed(!(failure instanceof ApiError && failure.status === 401));
        setReady(true);
      });
    return () => { cancelled = true; };
  }, []);
  if (!ready) return <main className="sb-page sb-login" data-testid="welcome-loading" />;
  if (!authed) return <StarboardWelcome />;
  return <StarboardHome onSignedOut={onSignedOut} />;
}

export function StarboardHome({ onSignedOut }: { onSignedOut?: () => void } = {}) {
  const router = useRouter();
  const [data, setData] = useState<HomeData | null>(null);
  const [error, setError] = useState("");
  const [refresh, setRefresh] = useState(0);
  useFocusEffect(useCallback(() => {
    let cancelled = false;
    let timer: ReturnType<typeof setTimeout>;
    async function load() {
      try {
        const me = await api("/api/me");
        if (needsOnboarding(me)) {
          router.replace("/onboarding");
          return;
        }
        const { user } = me;
        const [mine, open] = await Promise.all([listMyParties(), listOpenParties()]);
        if (cancelled) return;
        const live = new Map([...mine, ...open].filter((party) => party.status === "live" && party.state !== "ended").map((party) => [party.id, party]));
        setData({ name: user.display_name, parties: [...live.values()].slice(0, 3), resume: mine.find((party) => live.has(party.id)), updatedAt: new Date() });
        setError("");
      } catch (failure) {
        if (cancelled) return;
        if (failure instanceof ApiError && failure.status === 401) {
          setData(null);
          if (onSignedOut) onSignedOut();
          else router.replace("/");
          return;
        }
        setError("Could not load live parties. Check your connection.");
      }
      if (!cancelled) timer = setTimeout(load, 10000);
    }
    void load();
    return () => { cancelled = true; clearTimeout(timer); };
  }, [router, refresh, onSignedOut]));

  return (
    <main className="sb-page sb-home" data-testid="starboard-home">
      <header className="sb-home-header">
        <div>
          <h1>{data?.name ? `Welcome back, ${data.name}` : "Welcome to Star Party"}</h1>
          <p>Join astronomers around the world to image the universe together.</p>
        </div>
        <Link href="/profile" asChild><a className="sb-button sb-profile" aria-label="Profile"><Symbol name="profile" /> <span className="sb-profile-name">{data?.name || "Profile"}</span></a></Link>
      </header>
      <div className="sb-actions">
        <Link href="/party/host" asChild>
          <a className="sb-action"><Symbol name="scope" /><strong>I want to be a host</strong><span>Check GPU, memory, and party-size cap</span></a>
        </Link>
        <Link href="/party/create" asChild>
          <a className="sb-action"><Symbol name="scope" /><strong>Create a Party</strong><span>Host a collaborative imaging session</span></a>
        </Link>
        <Link href="/party/join" asChild>
          <a className="sb-action sb-secondary"><Symbol name="users" /><strong>Join a Party</strong><span>Find and contribute to a session</span></a>
        </Link>
      </div>
      <section className="sb-live" aria-labelledby="sb-live-title">
        <div className="sb-section-header">
          <h2 id="sb-live-title">Live Star Parties</h2>
          {!error && data?.resume && <Link href={`/party/${data.resume.id}` as const} asChild><a className="sb-browse">Resume: {data.resume.name || data.resume.target?.name || "Star Party"} →</a></Link>}
        </div>
        <div className="sb-live-meta">
          {data && <p>Last updated <time dateTime={data.updatedAt.toISOString()}>{data.updatedAt.toLocaleTimeString()}</time></p>}
        </div>
        {error ? <div role="status"><p>{data && "Live status is stale. "}{error}</p><button className="sb-button" onClick={() => setRefresh(refresh + 1)}>Retry</button></div>
          : !data ? <p role="status">Loading parties…</p>
          : !data.parties.length ? <p role="status">No live parties right now.</p>
          : <div className="sb-cards">{data.parties.map((party) => {
            const title = party.name || party.target?.name || "Star Party";
            const art = targetArtwork(party.target?.name || "");
            const count = party.member_count;
            return <Link key={party.id} href={`/party/${party.id}` as const} asChild>
              <a className="sb-card sb-live-card">
                {art && <img src={assetRoot + (art.wide ?? art.thumbnail)} alt="" />}
                <div><strong>{title}</strong><span className="sb-live-tag">Live</span></div>
                <p>{count === undefined ? party.target?.name : `${count} ${count === 1 ? "participant" : "participants"}`}</p>
                {art && <p className="sb-art-caption">Target illustration</p>}
              </a>
            </Link>;
          })}</div>}
      </section>
      <section aria-labelledby="sb-catalog-title">
        <h2 id="sb-catalog-title">Explore the target catalog</h2>
        <p>AI-generated illustrations from the Starboard design kit</p>
        {!data?.parties.length && <div className="sb-cards">{[["M31", "Andromeda Galaxy"], ["M33", "Triangulum Galaxy"], ["M51", "Whirlpool Galaxy"]].map(([id, name]) => (
          <figure key={id} className="sb-card">
            <picture>
              <source media="(max-width: 600px)" srcSet={assetRoot + targetArtwork(id)?.detail} />
              <img src={assetRoot + targetArtwork(id)?.wide} alt="" />
            </picture>
            <figcaption><strong>{id} · {name}</strong></figcaption>
          </figure>
        ))}</div>}
        <details className="sb-catalog">
          <summary>See all target illustrations</summary>
          <div className="sb-cards">{Object.entries(catalogArt).map(([id, art]) => (
            <figure key={id} className="sb-card">
              <img src={assetRoot + art.thumbnail} alt="" loading="lazy" />
              <figcaption><strong>{id === "M81-M82" ? "M81 / M82" : id}</strong></figcaption>
            </figure>
          ))}</div>
        </details>
      </section>
    </main>
  );
}

export function StarboardSettings() {
  const night = useNightMode();
  function toggle() {
    const next = !night;
    writeNightPref(webStore(), next);
    applyNightClass(document.documentElement, next, readCanvasColorPref(webStore()));
  }
  return <main className="sb-page sb-home sb-settings">
    <h1>Settings</h1>
    <button className="sb-button" type="button" data-testid="night-mode-toggle" aria-pressed={night} onClick={toggle}>Red-Light Night Mode</button>
    <a className="sb-button" href={night ? "/host/dashboard?night=1" : "/host/dashboard"}>Host dashboard</a>
    <Link href="/tonight" asChild><a className="sb-button">Tonight</a></Link>
    <Link href="/sky" asChild><a className="sb-button">Sky</a></Link>
    <a className="sb-button" href={night ? "/static/host/bortle_red.html?embed=1" : "/static/host/bortle.html?embed=1"}>Bortle</a>
    <Link href="/fields" asChild><a className="sb-button">Fields</a></Link>
    <NotificationPrefs web />
  </main>;
}
