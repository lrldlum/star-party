import test from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import {
  loginIdentityError,
  loginPasswordError,
  passwordHint,
  signupConfirmError,
  signupEmailError,
  signupNameError,
  signupPasswordError,
} from "../src/authForm";
import { loginHeroPath, loginHeroUrl } from "../src/loginHero";

const HERE = path.dirname(new URL(import.meta.url).pathname);

test("hero artwork paths pick the designer desktop and mobile webp files", () => {
  assert.equal(loginHeroPath(false), "/static/starboard/login_hero_desktop.webp");
  assert.equal(loginHeroPath(true), "/static/starboard/login_hero_mobile.webp");
  assert.equal(loginHeroUrl("https://app.example.test/", true), "https://app.example.test/static/starboard/login_hero_mobile.webp");
});

test("native and web sign-in use the Maine map backgrounds for Light and Dark Mode", () => {
  const dark = path.join(HERE, "../assets/login/signin_bg_dark.jpg");
  const lightBg = path.join(HERE, "../assets/login/signin_bg_light.jpg");
  assert.equal(fs.existsSync(dark), true);
  assert.equal(fs.existsSync(lightBg), true);
  assert.ok(fs.statSync(dark).size > 50_000);
  assert.ok(fs.statSync(lightBg).size > 50_000);
  const epic = fs.readFileSync(path.join(HERE, "../src/EpicHomeLogin.tsx"), "utf8");
  assert.match(epic, /signin_bg_dark\.jpg/);
  assert.match(epic, /signin_bg_light\.jpg/);
  assert.match(epic, /objectFit: "cover"/);
  assert.match(epic, /objectPosition: "center"/);
  assert.match(epic, /typeof mod === "string"/);
  assert.doesNotMatch(epic, /login_hero_mobile\.webp/);
});

test("login and signup validation catch empty and mismatched fields", () => {
  assert.equal(loginIdentityError(""), "Enter your email or username.");
  assert.equal(loginIdentityError("ada"), "");
  assert.equal(loginPasswordError(""), "Enter your password.");
  assert.equal(signupNameError("A"), "Enter a display name with at least 2 characters.");
  assert.equal(signupEmailError("not-an-email"), "Enter an email address.");
  assert.equal(signupPasswordError("short"), "Password must be at least 8 characters.");
  assert.equal(signupConfirmError("abcdefgh", "abcdefgH"), "Passwords do not match.");
  assert.match(passwordHint(), /8 characters/);
});

test("Welcome, Login, and Create Account share the epic Home + Login screen", () => {
  const index = fs.readFileSync(path.join(HERE, "../app/index.tsx"), "utf8");
  const login = fs.readFileSync(path.join(HERE, "../app/login.tsx"), "utf8");
  const signup = fs.readFileSync(path.join(HERE, "../app/signup.tsx"), "utf8");
  const epic = fs.readFileSync(path.join(HERE, "../src/EpicHomeLogin.tsx"), "utf8")
    + fs.readFileSync(path.join(HERE, "../src/loginHero.ts"), "utf8");
  const tonight = fs.readFileSync(path.join(HERE, "../app/(tabs)/tonight.tsx"), "utf8");
  const profile = fs.readFileSync(path.join(HERE, "../app/profile/index.tsx"), "utf8");
  assert.match(index, /EpicHomeLogin/);
  assert.match(index, /hasValidSession/);
  assert.equal(index.includes("welcome-signin"), false);
  assert.match(login, /EpicHomeLogin/);
  assert.match(signup, /EpicHomeLogin/);
  assert.match(epic, /One sky\. Many telescopes\./);
  assert.match(epic, /auth-tab-signin/);
  assert.match(epic, /auth-tab-signup/);
  assert.match(epic, /login-toggle-password/);
  assert.match(epic, /login-error/);
  assert.match(epic, /Remember me/);
  assert.match(epic, /signin_bg_dark\.jpg/);
  assert.match(epic, /signin_bg_light\.jpg/);
  assert.match(epic, /contentFit="cover"/);
  assert.match(epic, /contentPosition="center"/);
  assert.match(epic, /AppearanceToggle/);
  assert.match(epic, /resolved === "light"/);
  assert.match(tonight, /signOut/);
  assert.match(tonight, /\/login/);
  assert.match(profile, /signOut/);
});

test("desktop launch opens login when no session is present", () => {
  const client = fs.readFileSync(path.join(HERE, "../../packaging/windows/desktop/client-main.js"), "utf8");
  const legacy = fs.readFileSync(path.join(HERE, "../../packaging/windows/desktop/main.js"), "utf8");
  assert.match(client, /\/login/);
  assert.match(client, /sessionIsValid/);
  assert.equal(client.includes("await injectSession(origin, token)"), false);
  assert.equal(client.includes("await injectSession(desktopOrigin, token)"), false);
  assert.match(legacy, /origin \+ "\/login"/);
});
