// Welcome / intro gate: unauthenticated visitors see the introduction first;
// a valid session skips it. Copy and CTA destinations live here so unit tests
// can cover rendering contracts without mounting React Native.

export const WELCOME_SIGN_IN_HREF = "/login" as const;
export const WELCOME_SIGN_UP_HREF = "/signup" as const;
export const WELCOME_BROWSE_HREF = "/party" as const;
export const WELCOME_TONIGHT_HREF = "/(tabs)/tonight" as const;
export const WELCOME_DESKTOP_HOME_HREF = "/" as const;

export const welcomeCopy = {
  kicker: "STAR PARTY · LIVE COLLABORATIVE STACKING",
  title: "Everyone’s subs.\nOne deeper master.",
  lede: "Star Party stacks telescope frames together, live. Join a star party, watch the shared master deepen, and contribute lights from your own rig.",
  features: [
    {
      id: "stack",
      icon: "layers" as const,
      title: "Live collaborative stacking",
      body: "Everyone images the same object. Accepted frames from each rig flow into one shared stack that updates as the night goes on.",
    },
    {
      id: "parties",
      icon: "users" as const,
      title: "Join or watch live star parties",
      body: "Open a party, follow the live view, and see the combined picture get deeper with every contributor.",
    },
    {
      id: "asiair",
      icon: "telescope" as const,
      title: "Contribute from a telescope or ASIAIR",
      body: "Send calibrated lights from your ASIAIR or import frames from the rig beside the scope. Star Party only reads the share.",
    },
  ],
  signIn: "Sign in",
  createAccount: "Create account",
  browse: "Browse live parties",
} as const;

export type WelcomeCta = { href: string; testID: string; title: string };

export function welcomeCtas(signupEnabled: boolean): {
  signIn: WelcomeCta;
  createAccount: WelcomeCta | null;
  browse: WelcomeCta;
} {
  return {
    signIn: { href: WELCOME_SIGN_IN_HREF, testID: "welcome-signin", title: welcomeCopy.signIn },
    createAccount: signupEnabled
      ? { href: WELCOME_SIGN_UP_HREF, testID: "welcome-signup", title: welcomeCopy.createAccount }
      : null,
    browse: { href: WELCOME_BROWSE_HREF, testID: "welcome-browse", title: welcomeCopy.browse },
  };
}

/** Host-mode desktop windows disable public signup; every other surface keeps it. */
export function signupEnabled(opts: { localHost?: boolean } = {}): boolean {
  return opts.localHost !== true;
}

export type WelcomeGate = "loading" | "welcome" | "app";

export function welcomeGate(opts: { ready: boolean; authed: boolean }): WelcomeGate {
  if (!opts.ready) return "loading";
  return opts.authed ? "app" : "welcome";
}

/** Where a signed-in visitor lands after the intro is skipped. */
export function signedInHome(desktopShell: boolean): string {
  return desktopShell ? WELCOME_DESKTOP_HOME_HREF : WELCOME_TONIGHT_HREF;
}

/**
 * A stored token is enough to skip the intro. On same-origin web a cookie
 * session can exist without a local token, so the caller may probe /api/me.
 */
export async function resolveWelcomeSession(deps: {
  getToken: () => Promise<string | null | undefined>;
  probeCookieSession?: () => Promise<boolean>;
}): Promise<boolean> {
  const token = await deps.getToken();
  if (token) return true;
  if (deps.probeCookieSession) return deps.probeCookieSession();
  return false;
}

type WelcomeListener = () => void;
let welcomeVisible = false;
const welcomeListeners = new Set<WelcomeListener>();

export function setWelcomeVisible(visible: boolean): void {
  if (welcomeVisible === visible) return;
  welcomeVisible = visible;
  for (const listener of welcomeListeners) listener();
}

export function isWelcomeVisible(): boolean {
  return welcomeVisible;
}

export function subscribeWelcomeVisible(listener: WelcomeListener): () => void {
  welcomeListeners.add(listener);
  return () => { welcomeListeners.delete(listener); };
}
