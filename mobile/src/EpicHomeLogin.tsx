// Epic Home + Login: dark-sky hero, brand pitch, and a glass Sign In / Create Account card.
// Used by unauthenticated /, /login and /signup on web, desktop Starboard, and native phones.
import { Image as ExpoImage } from "expo-image";
import { useLocalSearchParams, useRouter } from "expo-router";
import { useEffect, useMemo, useState } from "react";
import {
  ActivityIndicator,
  Image,
  KeyboardAvoidingView,
  Platform,
  Pressable,
  ScrollView,
  StyleSheet,
  Switch,
  Text,
  TextInput,
  View,
  useWindowDimensions,
} from "react-native";
import { api, getServer, isSameOriginWeb, setServer, setToken, setTokenPersistence } from "./api";
import {
  loginIdentityError,
  loginPasswordError,
  passwordHint,
  signupConfirmError,
  signupEmailError,
  signupNameError,
  signupPasswordError,
} from "./authForm";
import { isDesktopHostShell } from "./hosting";
import { hasValidSession } from "./session";
import { webStorageKey } from "./storage/webProfile";
import { ServerRow, useServerField } from "./v5/ServerRow";
import { notifySplashSignIn } from "./splashIntro";
import { themedSheet } from "./themedStyles";
import { colors } from "./theme";
import { AppearanceToggle, useAppearance } from "./Appearance";
import { useSafeAreaInsets } from "react-native-safe-area-context";

const SIGNIN_BG_DARK = require("../assets/login/signin_bg_dark.jpg");
const SIGNIN_BG_LIGHT = require("../assets/login/signin_bg_light.jpg");

function assetUri(mod: unknown): string {
  if (typeof mod === "string") return mod;
  if (mod && typeof mod === "object") {
    const uri = (mod as { uri?: unknown; default?: unknown }).uri ?? (mod as { default?: unknown }).default;
    if (typeof uri === "string") return uri;
  }
  try {
    const resolve = (Image as { resolveAssetSource?: (source: unknown) => { uri?: string } | undefined }).resolveAssetSource;
    return resolve?.(mod)?.uri || "";
  } catch {
    return "";
  }
}

const ICON = require("../assets/icon.png");
const HEADLINE = "One sky. Many telescopes.";
const PITCH =
  "Collaborative live deep-sky stacking across multiple rigs in real time, with live preview, automatic calibration and frame quality, on Windows, macOS, iPhone, Android, and the web.";
const FEATURES = [
  "Live multi-rig stacking",
  "Live preview",
  "Auto calibration",
  "Frame quality checks",
  "Windows · macOS · iPhone · Android · Web",
];
export function safeNext(next: unknown): string | null {
  return typeof next === "string" && /^\/(?!\/)[\w\-/?=&.%]*$/.test(next) ? next : null;
}

function afterAuthPath(next: unknown) {
  return (safeNext(next) ?? (isDesktopHostShell() ? "/" : "/(tabs)/tonight")) as "/";
}

function localHostOnly() {
  try {
    return !!document.querySelector('meta[name="starparty-local-host"]');
  } catch {
    return false;
  }
}

/** True for any browser served by a host-mode server (signup is disabled there), not only the desktop shell. */
function hostModeServer() {
  try {
    return !!document.querySelector('meta[name="starparty-host-mode"]') || localHostOnly();
  } catch {
    return false;
  }
}

function ensureStarboardCss(lightOverride?: boolean) {
  if (Platform.OS !== "web") return;
  try {
    const doc = document;
    if (doc.getElementById("starparty-desktop")) return;
    if (!doc.getElementById("starparty-home-login-css")) {
      const link = doc.createElement("link");
      link.id = "starparty-home-login-css";
      link.rel = "stylesheet";
      link.href = "/static/starboard/starboard.css";
      doc.head.appendChild(link);
    }
    if (!isDesktopHostShell()) {
      const style = (doc.getElementById("starparty-phone-apple-css") as HTMLStyleElement | null) || doc.createElement("style");
      style.id = "starparty-phone-apple-css";
      const light = lightOverride ?? (() => {
        try {
          const night = localStorage.getItem("sp-night") === "1";
          const pref = localStorage.getItem("sp-appearance") || "system";
          const sysLight = window.matchMedia?.("(prefers-color-scheme: light)").matches;
          return !night && (pref === "light" || (pref === "system" && sysLight));
        } catch { return false; }
      })();
      const layout = [
        "html,body,#root{height:100%;margin:0}",
        ".sb-home-login{min-height:100%;display:grid;grid-template-columns:1.1fr .9fr;align-items:stretch;position:relative;overflow:auto}",
        ".sb-sky{position:absolute;top:0;right:0;bottom:0;left:0;z-index:0;overflow:hidden;opacity:1}",
        ".sb-sky-hero,.sb-sky-hero img,.sb-sky-hero picture{width:100%;height:100%;object-fit:cover;object-position:center;display:block}",
        ".sb-home-hero,.sb-auth-card{position:relative;z-index:1;padding:20px 24px}",
        ".sb-home-hero h1{font-size:28px;line-height:34px;margin:8px 0}",
        ".sb-home-chips{display:flex;flex-wrap:wrap;gap:8px;padding:0;margin:12px 0 0;list-style:none}",
        ".sb-auth-card{align-self:center;margin:16px;padding:16px 18px;border-radius:18px;max-width:420px}",
        ".sb-auth-tabs{display:flex;gap:8px;margin-bottom:12px}",
        ".sb-auth-card label{display:block;font-size:13px;margin:8px 0 4px}",
        ".sb-auth-card input:not([type=checkbox]){width:100%;min-height:36px;border-radius:10px;border:1px solid;padding:6px 10px;box-sizing:border-box}",
        ".sb-auth-card input[type=checkbox]{width:16px;height:16px;min-height:16px;margin-right:6px}",
        ".sb-password{display:flex;gap:8px;align-items:center}",
        ".sb-login-options{display:flex;justify-content:space-between;align-items:center;margin:8px 0}",
        "@media (orientation:portrait){.sb-home-login{grid-template-columns:1fr}}",
      ];
      style.textContent = (light ? [
        "html,body,.sb-page,.sb-login,.sb-home-login{background:#F4F7FA!important;color:#1D1D1F!important}",
        ".sb-home-hero,.sb-home-hero h1,.sb-home-pitch,.sb-home-kicker,.sb-brand,.sb-home-chips li,.sb-auth-card,label,.sb-hint,.sb-login-options{color:#1D1D1F!important}",
        ".sb-sky{opacity:1}",
        ".sb-home-hero{background:rgba(255,255,255,.42);border-radius:18px}",
        ".sb-auth-card{background:rgba(255,255,255,.92)!important;border:1px solid rgba(0,0,0,.12)!important}",
        ".sb-primary,.sb-button.sb-primary{background:#A8540C!important;color:#FFFFFF!important;border-radius:16px!important;min-height:32px!important;height:32px!important}",
        ".sb-button{border-radius:16px!important;color:#1D1D1F!important}",
        "[data-testid=auth-tab-signin].is-on,[data-testid=auth-tab-signup].is-on{background:#A8540C!important;color:#FFFFFF!important;border-radius:14px!important}",
        "[data-testid=login-forgot],.sb-browse,a{color:#A8540C!important}",
        "input,textarea{background:#FFFFFF!important;border-color:rgba(60,60,67,.28)!important;color:#1D1D1F!important}",
      ] : [
        "html,body,.sb-page,.sb-login,.sb-home-login{background:#071018!important;color:#F5F5F7!important}",
        ".sb-home-hero,.sb-auth-card,label{color:#F5F5F7!important}",
        ".sb-sky{opacity:1}",
        ".sb-home-hero{background:rgba(4,8,14,.38);border-radius:18px}",
        ".sb-auth-card{background:rgba(14,21,32,.90)!important}",
        ".sb-primary,.sb-button.sb-primary{background:#F2A65E!important;color:#1a1208!important;border-radius:16px!important;min-height:32px!important;height:32px!important}",
        ".sb-button{border-radius:16px!important}",
        "[data-testid=auth-tab-signin].is-on,[data-testid=auth-tab-signup].is-on{background:#F2A65E!important;color:#1a1208!important;border-radius:14px!important}",
        "[data-testid=login-forgot],.sb-browse{color:#F2A65E!important}",
        "input,textarea{background:#181A1F!important;border-color:rgba(255,255,255,0.09)!important;color:#F5F5F7!important}",
        "a{color:#F2A65E!important}",
      ]).concat(layout).join("");
      if (!style.parentNode) doc.head.appendChild(style);
    }
  } catch {
    /* native */
  }
}

type Mode = "signin" | "signup";

export function EpicHomeLogin({ initialMode = "signin" }: { initialMode?: Mode }) {
  const router = useRouter();
  const { next } = useLocalSearchParams<{ next?: string }>();
  const srv = useServerField();
  const { width, height } = useWindowDimensions();
  const compact = width < 760 || height < 700;
  const phone = width < 760;
  const [mode, setMode] = useState<Mode>(initialMode);
  const [identity, setIdentity] = useState("");
  const [password, setPassword] = useState("");
  const [name, setName] = useState("");
  const [email, setEmail] = useState("");
  const [confirm, setConfirm] = useState("");
  const [consent, setConsent] = useState(false);
  const [remember, setRemember] = useState(true);
  const [visible, setVisible] = useState(false);
  const [recovery, setRecovery] = useState(false);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [heroOk, setHeroOk] = useState(false);
  const [heroBase, setHeroBase] = useState("");
  const portrait = height >= width;
  const hostMode = Platform.OS === "web" && hostModeServer();
  const canSignUp = !hostMode;
  const { resolved } = useAppearance();
  const insets = useSafeAreaInsets();
  const light = resolved === "light";
  useEffect(() => {
    if (!canSignUp && mode === "signup") setMode("signin");
  }, [canSignUp, mode]);
  const rememberKey = webStorageKey("starboard-remembered-email");

  useEffect(() => { ensureStarboardCss(light); }, [light]);
  useEffect(() => {
    void getServer().then((server) => setHeroBase(server)).catch(() => setHeroBase(""));
  }, []);
  useEffect(() => {
    try {
      const saved = localStorage.getItem(rememberKey);
      if (saved) { setIdentity(saved); setRemember(true); }
    } catch { /* optional */ }
  }, [rememberKey]);
  useEffect(() => {
    let cancelled = false;
    void hasValidSession().then((ok) => {
      if (!cancelled && ok) router.replace(afterAuthPath(next));
    });
    return () => { cancelled = true; };
  }, [next, router]);

  const fieldErrors = useMemo(() => {
    if (mode === "signin") {
      return { identity: loginIdentityError(identity), password: loginPasswordError(password) };
    }
    return {
      name: signupNameError(name),
      email: signupEmailError(email),
      password: signupPasswordError(password),
      confirm: signupConfirmError(password, confirm),
    };
  }, [mode, identity, password, name, email, confirm]);

  async function persistRemember() {
    try {
      if (remember) localStorage.setItem(rememberKey, identity.trim());
      else localStorage.removeItem(rememberKey);
    } catch { /* optional */ }
  }

  async function submit() {
    setError("");
    if (mode === "signin") {
      const idErr = loginIdentityError(identity);
      const pwErr = loginPasswordError(password);
      if (idErr || pwErr) { setError(idErr || pwErr); return; }
    } else {
      const errs = [signupNameError(name), signupEmailError(email), signupPasswordError(password), signupConfirmError(password, confirm)];
      const first = errs.find(Boolean);
      if (first) { setError(first); return; }
      if (!consent) { setError("Tick the box to share the combined master. That is the point of the project."); return; }
    }
    setBusy(true);
    try {
      if (srv.server.trim() && !isSameOriginWeb()) await setServer(srv.server.trim());
      const payload = mode === "signin"
        ? await api("/api/auth/login", { method: "POST", body: JSON.stringify({ email: identity.trim(), password, remember }) })
        : await api("/api/auth/signup", {
          method: "POST",
          body: JSON.stringify({ email: email.trim(), password, display_name: name.trim(), share_consent: consent }),
        });
      // Remember me unchecked: keep the token for this browser session only (never in localStorage).
      setTokenPersistence(mode === "signin" ? remember : true);
      try { await setToken(payload.token); } catch { /* kept in memory by setToken */ }
      if (mode === "signin") await persistRemember();
      notifySplashSignIn();
      router.replace(afterAuthPath(next));
    } catch (err) {
      setError(err instanceof Error ? err.message : mode === "signin" ? "Could not sign in." : "Could not create the account.");
    } finally {
      setBusy(false);
    }
  }

  async function continueOnThisComputer() {
    setError("");
    setBusy(true);
    try {
      const payload = await api("/api/auth/desktop", { method: "POST", body: JSON.stringify({}) });
      setTokenPersistence(true);
      try { await setToken(payload.token); } catch { /* kept in memory */ }
      notifySplashSignIn();
      router.replace(afterAuthPath(next));
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not continue on this computer.");
    } finally {
      setBusy(false);
    }
  }

  if (Platform.OS === "web") {
    return (
      <WebEpic
        mode={mode}
        setMode={setMode}
        identity={identity}
        setIdentity={setIdentity}
        password={password}
        setPassword={setPassword}
        name={name}
        setName={setName}
        email={email}
        setEmail={setEmail}
        confirm={confirm}
        setConfirm={setConfirm}
        consent={consent}
        setConsent={setConsent}
        remember={remember}
        setRemember={setRemember}
        visible={visible}
        setVisible={setVisible}
        recovery={recovery}
        setRecovery={setRecovery}
        error={error}
        busy={busy}
        canSignUp={canSignUp}
        localHost={localHostOnly()}
        heroOk={heroOk}
        setHeroOk={setHeroOk}
        heroBase={heroBase}
        portrait={portrait}
        light={light}
        submit={submit}
        continueOnThisComputer={continueOnThisComputer}
        srv={srv}
      />
    );
  }

  return (
    <View style={[styles.screen, { backgroundColor: light ? "#F4F7FA" : "#071018" }]} testID={mode === "signup" ? "signup" : "login"}>
      <ExpoImage
        source={light ? SIGNIN_BG_LIGHT : SIGNIN_BG_DARK}
        contentFit="cover"
        contentPosition="center"
        style={StyleSheet.absoluteFill}
        pointerEvents="none"
        testID="signin-map-bg"
      />
      <View style={[styles.heroScrim, { backgroundColor: light ? "rgba(255,255,255,0.22)" : "rgba(3,8,16,0.18)" }]} pointerEvents="none" />
      <View style={{ position: "absolute", top: Math.max(8, insets.top + 4), right: Math.max(12, insets.right + 8), zIndex: 2 }}>
        <AppearanceToggle compact />
      </View>
      <KeyboardAvoidingView style={{ flex: 1 }} behavior={Platform.OS === "ios" ? "padding" : undefined}>
        <ScrollView contentContainerStyle={[styles.nativeScroll, compact && { paddingTop: 16 }, { paddingLeft: Math.max(20, insets.left + 12), paddingRight: Math.max(20, insets.right + 12), paddingBottom: Math.max(32, insets.bottom + 16) }]} keyboardShouldPersistTaps="handled">
          <View style={[styles.heroCopy, light && { backgroundColor: "rgba(255,255,255,0.55)" }]}>
          <View style={styles.brandRow}>
            <Image source={ICON} style={styles.icon} />
            <Text style={[styles.wordmark, light && { color: "#1D1D1F" }]}>Polaroy Star Party</Text>
          </View>
          {!phone || height > 700 ? (
            <>
              <Text style={[styles.headline, light && { color: "#1D1D1F" }]}>{HEADLINE}</Text>
              <Text style={[styles.pitch, light && { color: "#1D1D1F" }]}>{PITCH}</Text>
              <View style={styles.chips}>
                {FEATURES.map((item) => <Text key={item} style={[styles.chip, light && { color: "#1D1D1F", backgroundColor: "rgba(255,255,255,0.78)", borderColor: "rgba(15,118,110,0.45)" }]}>{item}</Text>)}
              </View>
            </>
          ) : (
            <Text style={[styles.headline, light && { color: "#1D1D1F" }]}>{HEADLINE}</Text>
          )}
          </View>
          <View style={styles.card} testID="auth-card">
            {canSignUp ? (
              <View style={styles.tabs}>
                <Pressable onPress={() => { setMode("signin"); setError(""); }} style={[styles.tab, mode === "signin" && styles.tabOn]} testID="auth-tab-signin">
                  <Text style={[styles.tabText, mode === "signin" && styles.tabTextOn]}>Sign In</Text>
                </Pressable>
                <Pressable onPress={() => { setMode("signup"); setError(""); }} style={[styles.tab, mode === "signup" && styles.tabOn]} testID="auth-tab-signup">
                  <Text style={[styles.tabText, mode === "signup" && styles.tabTextOn]}>Create Account</Text>
                </Pressable>
              </View>
            ) : null}
            {mode === "signin" ? (
              <>
                <Text style={styles.label}>Email or username</Text>
                <TextInput value={identity} onChangeText={setIdentity} autoCapitalize="none" autoCorrect={false} placeholder="you@example.com" placeholderTextColor="#7F8EA6" style={styles.input} testID="login-email" />
                <Text style={styles.label}>Password</Text>
                <View style={styles.passwordRow}>
                  <TextInput value={password} onChangeText={setPassword} secureTextEntry={!visible} placeholder="Password" placeholderTextColor="#7F8EA6" style={[styles.input, { flex: 1, marginBottom: 0 }]} testID="login-password" onSubmitEditing={submit} />
                  <Pressable onPress={() => setVisible(!visible)} style={styles.showBtn} testID="login-toggle-password"><Text style={styles.showText}>{visible ? "Hide" : "Show"}</Text></Pressable>
                </View>
                <View style={styles.options}>
                  <Pressable onPress={() => setRemember(!remember)} style={styles.remember} testID="login-remember">
                    <View style={[styles.check, remember && styles.checkOn]} />
                    <Text style={styles.optionText}>Remember me</Text>
                  </Pressable>
                  <Pressable onPress={() => setRecovery(!recovery)} testID="login-forgot"><Text style={styles.link}>Forgot password?</Text></Pressable>
                </View>
                {recovery ? <Text style={styles.help} testID="login-recovery">Star Party does not send reset email yet. Ask the person who invited you, or sign in on the computer that hosts the party.</Text> : null}
              </>
            ) : (
              <>
                <Text style={styles.label}>Display name</Text>
                <TextInput value={name} onChangeText={setName} placeholder="Alex at the pier" placeholderTextColor="#7F8EA6" style={styles.input} testID="signup-name" />
                <Text style={styles.label}>Email</Text>
                <TextInput value={email} onChangeText={setEmail} autoCapitalize="none" keyboardType="email-address" placeholder="you@example.com" placeholderTextColor="#7F8EA6" style={styles.input} testID="signup-email" />
                <Text style={styles.label}>Password</Text>
                <View style={styles.passwordRow}>
                  <TextInput value={password} onChangeText={setPassword} secureTextEntry={!visible} placeholder="Password" placeholderTextColor="#7F8EA6" style={[styles.input, { flex: 1, marginBottom: 0 }]} testID="signup-password" />
                  <Pressable onPress={() => setVisible(!visible)} style={styles.showBtn}><Text style={styles.showText}>{visible ? "Hide" : "Show"}</Text></Pressable>
                </View>
                <Text style={styles.help}>{passwordHint()}</Text>
                <Text style={styles.label}>Confirm password</Text>
                <TextInput value={confirm} onChangeText={setConfirm} secureTextEntry={!visible} placeholder="Confirm password" placeholderTextColor="#7F8EA6" style={styles.input} testID="signup-confirm" onSubmitEditing={submit} />
                <View style={styles.consentRow}>
                  <Switch value={consent} onValueChange={setConsent} trackColor={{ true: colors.pri, false: colors.surf3 }} testID="signup-consent" />
                  <Text style={styles.help}>I agree that masters built from my subs can be shared with the other contributors and shown publicly.</Text>
                </View>
              </>
            )}
            {error ? <Text style={styles.error} testID={mode === "signup" ? "signup-error" : "login-error"}>{error}</Text> : null}
            <Pressable onPress={submit} disabled={busy} style={[styles.primary, busy && { opacity: 0.6 }]} testID={mode === "signup" ? "signup-submit" : "login-submit"}>
              {busy ? <ActivityIndicator color="#1a1208" /> : <Text style={styles.primaryText}>{mode === "signup" ? "Create account" : "Sign in"}</Text>}
            </Pressable>
            <ServerRow {...srv} />
          </View>
          {Object.values(fieldErrors).some(Boolean) ? null : null}
        </ScrollView>
      </KeyboardAvoidingView>
    </View>
  );
}

function WebEpic(props: {
  mode: Mode; setMode(mode: Mode): void;
  identity: string; setIdentity(v: string): void;
  password: string; setPassword(v: string): void;
  name: string; setName(v: string): void;
  email: string; setEmail(v: string): void;
  confirm: string; setConfirm(v: string): void;
  consent: boolean; setConsent(v: boolean): void;
  remember: boolean; setRemember(v: boolean): void;
  visible: boolean; setVisible(v: boolean): void;
  recovery: boolean; setRecovery(v: boolean): void;
  error: string; busy: boolean; canSignUp: boolean; localHost: boolean;
  heroOk: boolean; setHeroOk(v: boolean): void;
  heroBase: string; portrait: boolean; light: boolean;
  submit(): Promise<void>; continueOnThisComputer(): Promise<void>;
  srv: ReturnType<typeof useServerField>;
}) {
  const {
    mode, setMode, identity, setIdentity, password, setPassword, name, setName, email, setEmail,
    confirm, setConfirm, consent, setConsent, remember, setRemember, visible, setVisible,
    recovery, setRecovery, error, busy, canSignUp, localHost, heroOk, setHeroOk, submit,
    continueOnThisComputer, srv, light,
  } = props;
  const mapSrc = assetUri(light ? SIGNIN_BG_LIGHT : SIGNIN_BG_DARK);
  return (
    <main className={`sb-page sb-login sb-home-login${heroOk ? " sb-has-hero" : ""}`} data-testid={mode === "signup" ? "signup" : "login"}>
      <div className="sb-sky" aria-hidden="true">
        <picture className="sb-sky-hero">
          <img
            src={mapSrc}
            alt=""
            data-testid="login-hero"
            style={{ width: "100%", height: "100%", objectFit: "cover", objectPosition: "center" }}
            onLoad={() => setHeroOk(true)}
            onError={() => { setHeroOk(false); }}
          />
        </picture>
      </div>
      <div style={{ position: "absolute", top: 10, right: 12, zIndex: 3 }}>
        <AppearanceToggle compact />
      </div>
      <section className="sb-home-hero">
        <div className="sb-brand sb-home-brand">
          <img src="/static/starboard/app-icon.png" alt="" />
          <strong>Polaroy Star Party</strong>
        </div>
        <p className="sb-home-kicker">Collaborative live stacking</p>
        <h1>{HEADLINE}</h1>
        <p className="sb-home-pitch">{PITCH}</p>
        <ul className="sb-home-chips">
          {FEATURES.map((item) => <li key={item}>{item}</li>)}
        </ul>
      </section>
      <section className="sb-auth-card" data-testid="auth-card">
        {canSignUp ? (
          <div className="sb-auth-tabs" role="tablist" aria-label="Account">
            <button type="button" role="tab" aria-selected={mode === "signin"} className={mode === "signin" ? "is-on" : undefined} data-testid="auth-tab-signin" onClick={() => setMode("signin")}>Sign In</button>
            <button type="button" role="tab" aria-selected={mode === "signup"} className={mode === "signup" ? "is-on" : undefined} data-testid="auth-tab-signup" onClick={() => setMode("signup")}>Create Account</button>
          </div>
        ) : <h2>Sign in to this host</h2>}
        <form onSubmit={(event) => { event.preventDefault(); void submit(); }}>
          {mode === "signin" ? (
            <>
              <label htmlFor="sb-email">Email or username</label>
              <input id="sb-email" data-testid="login-email" autoComplete="username" value={identity} onChange={(e) => setIdentity(e.target.value)} />
              <label htmlFor="sb-password">Password</label>
              <div className="sb-password">
                <input id="sb-password" data-testid="login-password" type={visible ? "text" : "password"} autoComplete="current-password" value={password} onChange={(e) => setPassword(e.target.value)} />
                <button type="button" data-testid="login-toggle-password" onClick={() => setVisible(!visible)} aria-controls="sb-password">{visible ? "Hide" : "Show"}</button>
              </div>
              <div className="sb-login-options">
                <label title="Keep this session on this device"><input type="checkbox" checked={remember} onChange={(e) => setRemember(e.target.checked)} data-testid="login-remember" /> Remember me</label>
                <button className="sb-browse" type="button" data-testid="login-forgot" aria-expanded={recovery} onClick={() => setRecovery(!recovery)}>Forgot password?</button>
              </div>
              {recovery ? <p id="sb-recovery" data-testid="login-recovery">Star Party does not send reset email yet. Ask the person who invited you, or sign in on the computer that hosts the party.</p> : null}
            </>
          ) : (
            <>
              <label htmlFor="sb-name">Display name / username</label>
              <input id="sb-name" data-testid="signup-name" autoComplete="nickname" value={name} onChange={(e) => setName(e.target.value)} />
              <label htmlFor="sb-signup-email">Email</label>
              <input id="sb-signup-email" data-testid="signup-email" type="email" autoComplete="email" value={email} onChange={(e) => setEmail(e.target.value)} />
              <label htmlFor="sb-signup-password">Password</label>
              <div className="sb-password">
                <input id="sb-signup-password" data-testid="signup-password" type={visible ? "text" : "password"} autoComplete="new-password" value={password} onChange={(e) => setPassword(e.target.value)} />
                <button type="button" onClick={() => setVisible(!visible)}>{visible ? "Hide" : "Show"}</button>
              </div>
              <p className="sb-hint">{passwordHint()}</p>
              <label htmlFor="sb-confirm">Confirm password</label>
              <input id="sb-confirm" data-testid="signup-confirm" type={visible ? "text" : "password"} autoComplete="new-password" value={confirm} onChange={(e) => setConfirm(e.target.value)} />
              <label className="sb-consent"><input type="checkbox" checked={consent} onChange={(e) => setConsent(e.target.checked)} data-testid="signup-consent" /> I agree that masters built from my subs can be shared with the other contributors and shown publicly.</label>
            </>
          )}
          {error ? <p role="alert" data-testid={mode === "signup" ? "signup-error" : "login-error"}>{error}</p> : null}
          <button className={localHost && mode === "signin" ? "sb-button" : "sb-button sb-primary"} data-testid={mode === "signup" ? "signup-submit" : "login-submit"} disabled={busy}>
            {busy ? "Working…" : mode === "signup" ? "Create account" : "Sign in"}
          </button>
          {localHost ? <button className={mode === "signin" ? "sb-button sb-primary" : "sb-button"} type="button" data-testid="login-continue-host" disabled={busy} onClick={() => void continueOnThisComputer()}>Continue on this computer</button> : null}
        </form>
        {!isSameOriginWeb() ? <p className="sb-hint">Server: {srv.server || "auto"}</p> : null}
      </section>
    </main>
  );
}

const styles = themedSheet(() => ({
  screen: { flex: 1, backgroundColor: colors.bg },
  starfield: { ...StyleSheet.absoluteFill, backgroundColor: "#000000" },
  nebula: { ...StyleSheet.absoluteFill, backgroundColor: "rgba(16,18,22,0.22)" },
  heroScrim: { ...StyleSheet.absoluteFill, backgroundColor: "rgba(3,6,10,0.18)" },
  heroCopy: {
    gap: 12,
    marginHorizontal: -10,
    paddingHorizontal: 10,
    paddingVertical: 12,
    borderRadius: 20,
    backgroundColor: "rgba(4, 8, 14, 0.42)",
  },
  nativeScroll: { paddingHorizontal: 20, paddingTop: 28, paddingBottom: 32, gap: 12 },
  brandRow: { flexDirection: "row", alignItems: "center", gap: 10 },
  icon: { width: 44, height: 44, borderRadius: 12 },
  wordmark: { color: "#F5F5F7", fontSize: 20, fontWeight: "700" },
  headline: { color: "#F5F5F7", fontSize: 28, lineHeight: 34, fontWeight: "800", marginTop: 8 },
  pitch: { color: "#E2EEF8", fontSize: 15, lineHeight: 21 },
  chips: { flexDirection: "row", flexWrap: "wrap", gap: 8 },
  chip: {
    color: "#E2EEF8",
    borderColor: "rgba(98,214,190,0.6)",
    borderWidth: 1,
    borderRadius: 999,
    paddingHorizontal: 10,
    paddingVertical: 6,
    overflow: "hidden",
    fontSize: 12,
    backgroundColor: "rgba(7, 13, 22, 0.76)",
  },
  card: { marginTop: 8, padding: 16, borderRadius: 14, backgroundColor: colors.surf, gap: 8, borderWidth: StyleSheet.hairlineWidth, borderColor: colors.line },
  tabs: { flexDirection: "row", backgroundColor: colors.surf3, borderRadius: 10, padding: 3, marginBottom: 8 },
  tab: { flex: 1, minHeight: 32, alignItems: "center", justifyContent: "center", borderRadius: 8 },
  tabOn: { backgroundColor: colors.surf },
  tabText: { color: colors.ink2, fontWeight: "700" },
  tabTextOn: { color: colors.ink },
  label: { color: colors.ink, fontWeight: "600", marginTop: 4 },
  input: { minHeight: 44, borderRadius: 10, borderWidth: StyleSheet.hairlineWidth, borderColor: colors.fieldLine, backgroundColor: colors.field, color: colors.ink, paddingHorizontal: 12, marginBottom: 4 },
  passwordRow: { flexDirection: "row", alignItems: "center", gap: 8 },
  showBtn: { minHeight: 44, minWidth: 56, alignItems: "center", justifyContent: "center" },
  showText: { color: colors.acc, fontWeight: "700" },
  options: { flexDirection: "row", justifyContent: "space-between", alignItems: "center", marginTop: 4 },
  remember: { flexDirection: "row", alignItems: "center", gap: 8, minHeight: 44 },
  check: { width: 18, height: 18, borderRadius: 4, borderWidth: 1, borderColor: "#687F98" },
  checkOn: { backgroundColor: "#62D6BE", borderColor: "#62D6BE" },
  optionText: { color: colors.ink },
  link: { color: colors.pri, fontWeight: "700" },
  help: { color: colors.ink2, fontSize: 13, lineHeight: 18, flex: 1 },
  consentRow: { flexDirection: "row", alignItems: "center", gap: 10, marginVertical: 6 },
  error: { color: colors.err, marginTop: 4 },
  primary: { height: 32, borderRadius: 16, backgroundColor: colors.pri, alignItems: "center", justifyContent: "center", marginTop: 8 },
  primaryText: { color: colors.priInk, fontWeight: "800", fontSize: 15 },
}));
