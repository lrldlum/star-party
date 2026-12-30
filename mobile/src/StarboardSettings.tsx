import { Link, useRouter } from "expo-router";
import { useCallback, useEffect, useState } from "react";
import type { FormEvent } from "react";
import { api, ApiError, setToken } from "./api";
import { COPYRIGHT_SHORT, PUBLISHER, SUPPORT_EMAIL, WEBSITE_HOST, WEBSITE_URL } from "./branding";
import { parseCoord } from "./settingsCoords";
import { readArrivalMuted, writeArrivalMuted } from "./subArrival";
import { AppearanceSegmented } from "./Appearance";
import { markSplashAfterSignOut } from "./splashIntro";

type MeUser = {
  display_name?: string;
  email?: string;
  latitude?: number | null;
  longitude?: number | null;
  bortle?: number | null;
};

function useNightMode() {
  const [night, setNight] = useState(() => {
    try { return document.documentElement.classList.contains("night"); } catch { return false; }
  });
  useEffect(() => {
    const root = document.documentElement;
    const observer = new MutationObserver(() => setNight(root.classList.contains("night")));
    observer.observe(root, { attributes: true, attributeFilter: ["class"] });
    return () => observer.disconnect();
  }, []);
  return night;
}

export function StarboardSettings() {
  const router = useRouter();
  const night = useNightMode();
  const [user, setUser] = useState<MeUser | null>(null);
  const [loadError, setLoadError] = useState("");
  const [lat, setLat] = useState("");
  const [lon, setLon] = useState("");
  const [locationStatus, setLocationStatus] = useState("");
  const [locationError, setLocationError] = useState("");
  const [savingLocation, setSavingLocation] = useState(false);
  const [signingOut, setSigningOut] = useState(false);
  const [arrivalMuted, setArrivalMuted] = useState(() => readArrivalMuted());

  const load = useCallback(async () => {
    try {
      const body = await api("/api/me");
      const next = (body?.user || null) as MeUser | null;
      setUser(next);
      setLat(next?.latitude != null ? String(next.latitude) : "");
      setLon(next?.longitude != null ? String(next.longitude) : "");
      setLoadError("");
    } catch (failure) {
      if (failure instanceof ApiError && failure.status === 401) {
        router.replace("/login");
        return;
      }
      setLoadError(failure instanceof Error ? failure.message : "Could not load settings.");
    }
  }, [router]);

  useEffect(() => { void load(); }, [load]);

  function toggleNight() {
    const next = !night;
    try { localStorage.setItem("sp-night", next ? "1" : "0"); } catch { /* keep the view usable */ }
    document.documentElement.classList.toggle("night", next);
  }

  async function saveLocation(event: FormEvent) {
    event.preventDefault();
    const latitude = parseCoord(lat, -90, 90);
    const longitude = parseCoord(lon, -180, 180);
    if ("error" in latitude) { setLocationError(latitude.error); setLocationStatus(""); return; }
    if ("error" in longitude) { setLocationError(longitude.error); setLocationStatus(""); return; }
    setSavingLocation(true);
    setLocationError("");
    setLocationStatus("");
    try {
      await api("/api/me/location", { method: "PUT", body: JSON.stringify({ latitude: latitude.value, longitude: longitude.value }) });
      setLocationStatus("Saved");
      await load();
    } catch (failure) {
      setLocationError(failure instanceof Error ? failure.message : "Could not save location.");
    } finally {
      setSavingLocation(false);
    }
  }

  async function signOut() {
    setSigningOut(true);
    try {
      await api("/api/auth/logout", { method: "POST" }).catch(() => {});
      await setToken(null);
      try { await markSplashAfterSignOut(); } catch { /* splash replay is optional */ }
      router.replace("/login");
    } finally {
      setSigningOut(false);
    }
  }

  const hostHref = night ? "/host/dashboard?night=1" : "/host/dashboard";
  const bortleHref = night ? "/static/host/bortle_red.html?embed=1" : "/static/host/bortle.html?embed=1";
  const origin = typeof location !== "undefined" ? location.origin : "";

  return (
    <main className="sb-page sb-settings" data-testid="starboard-settings">
      <header className="sb-settings-header">
        <div>
          <h1>Settings</h1>
          <p>Account, observing site, display, and host tools for this Star Party session.</p>
        </div>
      </header>
      {loadError ? <p className="sb-settings-alert" role="alert">{loadError}</p> : null}
      <div className="sb-settings-grid">
        <section className="sb-settings-card" aria-labelledby="sb-settings-account" data-testid="settings-account">
          <h2 id="sb-settings-account">Account & Profile</h2>
          <p>Your signed-in name and email. Rig photos and gear stay on Profile.</p>
          <dl className="sb-settings-meta">
            <div><dt>Name</dt><dd>{user?.display_name || "Signed in"}</dd></div>
            <div><dt>Email</dt><dd>{user?.email || "—"}</dd></div>
          </dl>
          <div className="sb-settings-actions">
            <Link href="/profile" asChild><a className="sb-button">Open Profile</a></Link>
          </div>
        </section>

        <section className="sb-settings-card" aria-labelledby="sb-settings-location" data-testid="settings-location">
          <h2 id="sb-settings-location">Observing Location</h2>
          <p>Used for sky forecasts and nearby parties. Only you see these coordinates.</p>
          <form className="sb-settings-form" onSubmit={saveLocation}>
            <label htmlFor="sb-settings-lat">Latitude</label>
            <input id="sb-settings-lat" data-testid="settings-latitude" inputMode="decimal" autoComplete="off" value={lat} onChange={(e) => { setLat(e.target.value); setLocationStatus(""); }} placeholder="e.g. 40.7" />
            <label htmlFor="sb-settings-lon">Longitude</label>
            <input id="sb-settings-lon" data-testid="settings-longitude" inputMode="decimal" autoComplete="off" value={lon} onChange={(e) => { setLon(e.target.value); setLocationStatus(""); }} placeholder="e.g. -74.0" />
            <div className="sb-settings-actions">
              <button className="sb-button sb-primary" data-testid="settings-save-location" disabled={savingLocation}>{savingLocation ? "Saving…" : "Save location"}</button>
              {locationStatus ? <span className="sb-settings-saved" role="status" data-testid="settings-location-saved">{locationStatus}</span> : null}
            </div>
            {locationError ? <p className="sb-settings-alert" role="alert">{locationError}</p> : null}
          </form>
        </section>

        <section className="sb-settings-card" aria-labelledby="sb-settings-host" data-testid="settings-host">
          <h2 id="sb-settings-host">Host & Connection / Rig Settings</h2>
          <p>Host telemetry, invites, and the imaging rigs this account uses.</p>
          <div className="sb-settings-actions">
            <a className="sb-button" href={hostHref}>Host dashboard</a>
            <Link href="/asiair" asChild><a className="sb-button">My Equipment</a></Link>
            <Link href="/profile/rig" asChild><a className="sb-button">Rig settings</a></Link>
          </div>
        </section>

        <section className="sb-settings-card" aria-labelledby="sb-settings-display" data-testid="settings-display">
          <h2 id="sb-settings-display">Display Preferences</h2>
          <p>Appearance follows System by default. Red night mode stays a separate one-tap override.</p>
          <div className="sb-settings-row" data-testid="settings-appearance">
            <div>
              <strong>Appearance</strong>
              <p>System tracks this computer. Light and Dark stay until you change them.</p>
            </div>
            <AppearanceSegmented />
          </div>
          <div className="sb-settings-row">
            <div>
              <strong>Red night mode</strong>
              <p>Turns the Starboard frame red until you switch it off.</p>
            </div>
            <button className="sb-button" type="button" data-testid="settings-night-mode" aria-pressed={night} onClick={toggleNight}>
              {night ? "On" : "Off"}
            </button>
          </div>
          <div className="sb-settings-row">
            <div>
              <strong>Live sub toasts</strong>
              <p>A quiet banner when a member's accepted sub lands. Turn off for zero toasts.</p>
            </div>
            <button className="sb-button" type="button" data-testid="settings-arrival-toasts" aria-pressed={!arrivalMuted} onClick={() => { const next = !arrivalMuted; writeArrivalMuted(next); setArrivalMuted(next); }}>
              {arrivalMuted ? "Off" : "On"}
            </button>
          </div>
        </section>

        <section className="sb-settings-card" aria-labelledby="sb-settings-tools" data-testid="settings-tools">
          <h2 id="sb-settings-tools">Observing tools</h2>
          <p>Tonight, Sky, Bortle, and Fields stay one tap away from Settings.</p>
          <div className="sb-settings-actions">
            <Link href="/tonight" asChild><a className="sb-button">Tonight</a></Link>
            <Link href="/sky" asChild><a className="sb-button">Sky</a></Link>
            <a className="sb-button" href={bortleHref}>Bortle</a>
            <Link href="/fields" asChild><a className="sb-button">Fields</a></Link>
          </div>
        </section>

        <section className="sb-settings-card" aria-labelledby="sb-settings-about" data-testid="settings-about">
          <h2 id="sb-settings-about">Session & Sign Out</h2>
          <p>Star Party desktop shell. Sign out ends this session on this computer.</p>
          <dl className="sb-settings-meta">
            <div><dt>Sky class</dt><dd>{user?.bortle != null ? `Bortle ${user.bortle}` : "Not set"}</dd></div>
          </dl>
          <div className="sb-settings-actions">
            <button className="sb-button" type="button" data-testid="settings-sign-out" disabled={signingOut} onClick={() => void signOut()}>
              {signingOut ? "Signing out…" : "Sign Out"}
            </button>
          </div>
        </section>

        <section className="sb-settings-card" aria-labelledby="sb-settings-legal" data-testid="settings-legal">
          <h2 id="sb-settings-legal">About & Legal</h2>
          <p>Star Party is published by {PUBLISHER}.</p>
          <dl className="sb-settings-meta">
            <div><dt>Publisher</dt><dd>{PUBLISHER}</dd></div>
            <div><dt>Copyright</dt><dd>{COPYRIGHT_SHORT}</dd></div>
            <div><dt>Website</dt><dd><a href={WEBSITE_URL}>{WEBSITE_HOST}</a></dd></div>
            <div><dt>Support</dt><dd><a href={`mailto:${SUPPORT_EMAIL}`}>{SUPPORT_EMAIL}</a></dd></div>
          </dl>
        </section>
      </div>

      <details className="sb-settings-advanced" data-testid="settings-advanced">
        <summary>Advanced</summary>
        <p>Diagnostics for this window. Host keys and saved coordinates stay off this screen.</p>
        <dl className="sb-settings-meta">
          <div><dt>App origin</dt><dd>{origin || "This window"}</dd></div>
          <div><dt>Night mode stored</dt><dd>{night ? "On" : "Off"}</dd></div>
          <div><dt>Location saved</dt><dd>{user?.latitude != null && user?.longitude != null ? "Yes" : "No"}</dd></div>
        </dl>
      </details>
    </main>
  );
}
