// Introduction / Welcome before login: copy, CTAs, session bypass, and screen wiring.
import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { join } from "node:path";
import {
  resolveWelcomeSession,
  signedInHome,
  signupEnabled,
  welcomeCopy,
  welcomeCtas,
  welcomeGate,
  WELCOME_SIGN_IN_HREF,
  WELCOME_SIGN_UP_HREF,
} from "../src/welcome";

const root = join(import.meta.dirname, "..");
const read = (rel: string) => readFileSync(join(root, rel), "utf8");

test("welcome copy introduces stacking, live parties, and ASIAIR / telescope contribution", () => {
  assert.match(welcomeCopy.kicker, /STAR PARTY/);
  assert.match(welcomeCopy.lede, /stacks telescope frames together, live/i);
  const blob = welcomeCopy.features.map((f) => `${f.title} ${f.body}`).join(" ");
  assert.match(blob, /collaborative stacking/i);
  assert.match(blob, /live star parties/i);
  assert.match(blob, /ASIAIR/);
  assert.match(blob, /telescope/i);
  assert.equal(welcomeCopy.features.length, 3);
});

test("primary CTA is Sign in to /login; Create account is offered when signup is supported", () => {
  const open = welcomeCtas(true);
  assert.equal(open.signIn.href, WELCOME_SIGN_IN_HREF);
  assert.equal(open.signIn.href, "/login");
  assert.equal(open.signIn.testID, "welcome-signin");
  assert.equal(open.signIn.title, "Sign in");
  assert.ok(open.createAccount);
  assert.equal(open.createAccount?.href, WELCOME_SIGN_UP_HREF);
  assert.equal(open.createAccount?.testID, "welcome-signup");

  const host = welcomeCtas(signupEnabled({ localHost: true }));
  assert.equal(host.createAccount, null);
  assert.equal(signupEnabled({ localHost: false }), true);
  assert.equal(signupEnabled(), true);
});

test("unauthenticated visitors see the welcome screen; a valid session bypasses it", () => {
  assert.equal(welcomeGate({ ready: false, authed: false }), "loading");
  assert.equal(welcomeGate({ ready: true, authed: false }), "welcome");
  assert.equal(welcomeGate({ ready: true, authed: true }), "app");
  assert.equal(signedInHome(false), "/(tabs)/tonight");
  assert.equal(signedInHome(true), "/");
});

test("session bypass uses a stored token, then a cookie probe when one is provided", async () => {
  assert.equal(await resolveWelcomeSession({ getToken: async () => "tok" }), true);
  assert.equal(await resolveWelcomeSession({ getToken: async () => null }), false);
  assert.equal(await resolveWelcomeSession({
    getToken: async () => null,
    probeCookieSession: async () => true,
  }), true);
  assert.equal(await resolveWelcomeSession({
    getToken: async () => "tok",
    probeCookieSession: async () => { throw new Error("token should skip the cookie probe"); },
  }), true);
});

test("welcome and login screens render the intro, Sign in CTA, and Back to welcome", () => {
  const welcome = read("app/index.tsx");
  const login = read("app/login.tsx");
  const starboard = read("src/Starboard.tsx");
  const back = read("src/BackButton.tsx");

  assert.match(welcome, /testID="welcome"/);
  assert.match(welcome, /welcomeCopy/);
  assert.match(welcome, /welcome-signin|ctas\.signIn\.testID/);
  assert.match(welcome, /resolveWelcomeSession/);
  assert.match(welcome, /Redirect href=\{signedInHome\(false\)/);
  assert.match(welcome, /StarboardEntry/);

  assert.match(starboard, /data-testid="welcome"/);
  assert.match(starboard, /data-testid=\{ctas\.signIn\.testID\}/);
  assert.match(starboard, /StarboardWelcome/);
  assert.match(starboard, /StarboardEntry/);
  assert.doesNotMatch(starboard, /router\.replace\("\/login"\)/);
  assert.match(starboard, /data-testid="login-back"/);
  assert.match(starboard, /router\.replace\("\/"\)/);

  assert.match(login, /safeNext/);
  assert.match(login, /\/api\/auth\/login/);
  assert.match(back, /login: "\/"/);
  assert.match(back, /ROOT_ROUTES = new Set\(\["index", "\(tabs\)\/tonight"\]\)/);
});
