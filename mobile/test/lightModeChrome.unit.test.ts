// Light / Dark / Red Night Mode chrome: screen tokens, header contrast, StatusBar, tab bar, WCAG, static audit.
import test from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import {
  chromeColors, LIVE_CANVAS, liveCanvasColor, statusBarBackground, statusBarStyle,
} from "../src/appearancePref";
import { LIGHT_PHONE, LIGHT_TOKENS } from "../src/lightTokens";
import { applyPhoneAppearance, phone } from "../src/phoneTokens";
import { applyResolvedPalette, colors } from "../src/theme";

const HERE = path.dirname(new URL(import.meta.url).pathname);
const MOBILE = path.join(HERE, "..");

function lin(channel: number): number {
  const c = channel / 255;
  return c <= 0.04045 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4;
}

function luminance(hex: string): number {
  const h = hex.replace("#", "");
  const r = parseInt(h.slice(0, 2), 16);
  const g = parseInt(h.slice(2, 4), 16);
  const b = parseInt(h.slice(4, 6), 16);
  return 0.2126 * lin(r) + 0.7152 * lin(g) + 0.0722 * lin(b);
}

function contrast(fg: string, bg: string): number {
  const a = luminance(fg);
  const b = luminance(bg);
  const lighter = Math.max(a, b);
  const darker = Math.min(a, b);
  return (lighter + 0.05) / (darker + 0.05);
}

function walk(dir: string, out: string[] = []): string[] {
  for (const name of fs.readdirSync(dir)) {
    const full = path.join(dir, name);
    const stat = fs.statSync(full);
    if (stat.isDirectory()) walk(full, out);
    else if (/\.(ts|tsx)$/.test(name)) out.push(full);
  }
  return out;
}

const THEME_FILES = new Set([
  "theme.ts", "lightTokens.ts", "phoneTokens.ts", "nightTheme.ts", "appearancePref.ts",
  "theaterMode.ts", "liveCompare.ts", "bortleScale.ts", "qrSvg.ts", "masters.ts", "subArrival.ts",
]);

const CANVAS_FILES = new Set([
  "ZoomableLiveImage.tsx", "FullscreenLive.tsx", "TheaterLiveView.tsx", "CompareSlider.tsx",
  "LivePreview.tsx", "DashboardPanel.tsx", "PhoneImmersive.tsx", "LiveImagePinsOverlay.tsx",
  "LiveAnnotationsOverlay.tsx", "PhonePartyCard.tsx", "EpicHomeLogin.tsx", "PartyCard.tsx",
  "sky.tsx", "masters.tsx", "master.tsx", "fields.tsx", "library.tsx",
  "sky-checker.tsx", "NightMode.tsx", "WalkupQrNative.tsx", "PartyRecapCard.tsx",
  "PartyLifecycle.tsx", "NightEmergenceExport.tsx", "SplashIntroOverlay.tsx",
  "ProceduralSkyCanvas.tsx", "ConditionTileIcon.tsx", "DeviceArt.tsx", "connect.tsx",
]);

test("Light Mode palette meets WCAG AA contrast on white and grouped surfaces", () => {
  const white = LIGHT_TOKENS.bg;
  const grouped = LIGHT_TOKENS.bg2;
  const pairs: Array<[string, string, string, number]> = [
    ["ink", LIGHT_TOKENS.ink, white, 4.5],
    ["ink2", LIGHT_TOKENS.ink2, white, 4.5],
    ["ink3", LIGHT_TOKENS.ink3, white, 4.5],
    ["muted", LIGHT_TOKENS.muted, white, 4.5],
    ["priInk on pri", LIGHT_TOKENS.priInk, LIGHT_TOKENS.pri, 4.5],
    ["acc", LIGHT_TOKENS.acc, white, 4.5],
    ["err", LIGHT_TOKENS.err, white, 4.5],
    ["ink on grouped", LIGHT_TOKENS.ink, grouped, 4.5],
    ["ink2 on grouped", LIGHT_TOKENS.ink2, grouped, 4.5],
    ["ink3 on grouped", LIGHT_TOKENS.ink3, grouped, 4.5],
    ["priInk on pri", LIGHT_TOKENS.priInk, LIGHT_TOKENS.pri, 4.5],
    ["tabActive", LIGHT_PHONE.tabActive, "#F9F9FB", 4.5],
    ["tabInactive", LIGHT_PHONE.tabInactive, "#F9F9FB", 4.5],
    ["phone ink", LIGHT_PHONE.ink, LIGHT_PHONE.canvas, 4.5],
    ["phone muted", LIGHT_PHONE.muted, LIGHT_PHONE.canvas, 4.5],
    ["phone section", LIGHT_PHONE.section, LIGHT_PHONE.canvas, 4.5],
  ];
  for (const [name, fg, bg, min] of pairs) {
    const ratio = contrast(fg, bg);
    assert.ok(ratio >= min, `${name} ${fg} on ${bg} is ${ratio.toFixed(2)} < ${min}`);
  }
});

test("Home and Live Party resolve Light / Dark / Night backgrounds cards and text", () => {
  applyResolvedPalette("light");
  applyPhoneAppearance("light");
  assert.equal(colors.bg, "#FFFFFF");
  assert.equal(colors.surf, "#FFFFFF");
  assert.equal(colors.ink, "#1D1D1F");
  assert.equal(phone.canvas, "#FFFFFF");
  assert.equal(phone.ink, "#1D1D1F");
  applyResolvedPalette("dark");
  applyPhoneAppearance("dark");
  assert.equal(colors.bg, "#090D14");
  assert.equal(colors.ink, "#FFFFFF");
  applyResolvedPalette("dark");
  applyPhoneAppearance("dark");
});

test("navigation header title contrast follows Light Dark Night", () => {
  assert.equal(chromeColors("light").background, "#FFFFFF");
  assert.equal(chromeColors("light").ink, "#1D1D1F");
  assert.ok(contrast(chromeColors("light").ink, chromeColors("light").background) >= 4.5);
  assert.equal(chromeColors("dark").ink, "#FFFFFF");
  assert.equal(chromeColors("dark").background, "#090D14");
  assert.ok(contrast(chromeColors("dark").ink, chromeColors("dark").background) >= 4.5);
  const layout = fs.readFileSync(path.join(MOBILE, "app/_layout.tsx"), "utf8");
  assert.match(layout, /chromeColors\(resolved\)/);
  assert.match(layout, /headerTitleStyle: \{ fontFamily: font\.b, fontSize: 15, color: chrome\.ink \}/);
  assert.match(layout, /headerTintColor: chrome\.ink/);
});

test("StatusBar is dark on Light screens and light on Dark Night and true-black Theater", () => {
  assert.equal(statusBarStyle("light", false), "dark");
  assert.equal(statusBarStyle("dark", false), "light");
  assert.equal(statusBarStyle("dark", false), "light");
  assert.equal(statusBarStyle("light", true), "light");
  assert.equal(statusBarBackground("light", false), "#FFFFFF");
  assert.equal(statusBarBackground("light", true), "#000000");
  const theater = fs.readFileSync(path.join(MOBILE, "src/TheaterLiveView.tsx"), "utf8");
  assert.match(theater, /<StatusBar style="light" \/>/);
  const full = fs.readFileSync(path.join(MOBILE, "src/FullscreenLive.tsx"), "utf8");
  assert.match(full, /<StatusBar style="light" \/>/);
  const room = fs.readFileSync(path.join(MOBILE, "app/party/[id].tsx"), "utf8");
  assert.match(room, /statusBarStyle\(resolved, !dash\)/);
  const bar = fs.readFileSync(path.join(MOBILE, "src/AppearanceStatusBar.tsx"), "utf8");
  assert.match(bar, /backgroundColor/);
  assert.match(bar, /setBarStyle/);
});

test("bottom tab bar keeps high-contrast active and inactive colors", () => {
  assert.ok(contrast(chromeColors("light").tabActive, chromeColors("light").tabBar) >= 4.5);
  assert.ok(contrast(chromeColors("light").tabInactive, chromeColors("light").tabBar) >= 4.5);
  assert.ok(contrast(chromeColors("dark").tabActive, chromeColors("dark").tabBar) >= 4.5);
  assert.ok(contrast(chromeColors("dark").tabInactive, chromeColors("dark").tabBar) >= 4.5);
  assert.ok(contrast(chromeColors("light").tabActiveInk, chromeColors("light").tabBar) >= 4.5);
  assert.ok(contrast(chromeColors("dark").tabActiveInk, chromeColors("dark").tabBar) >= 4.5);
  assert.ok(contrast(chromeColors("light").tabActive, chromeColors("light").tabBar) >= 3);
  const tab = fs.readFileSync(path.join(MOBILE, "src/PhoneTabBar.tsx"), "utf8");
  assert.match(tab, /chrome\.tabActiveFill/);
  assert.match(tab, /chrome\.tabActiveInk/);
  assert.match(tab, /chrome\.tabInactive/);
  assert.match(tab, /chrome\.tabBar/);
  assert.match(tab, /PHONE_SIDEBAR_ROW/);
  assert.match(tab, /phoneSidebarWidth\(ins\.left\)/);
  assert.match(tab, /phoneSidebarPadLeft\(ins\.left\)/);
  assert.doesNotMatch(tab, /paddingLeft: ins\.left/);
  assert.match(tab, /labelOn/);
  assert.match(tab, /flexDirection: "row"/);
});

test("true-black Live View canvas is preserved in Light Mode", () => {
  assert.equal(LIVE_CANVAS, "#000000");
  assert.equal(liveCanvasColor("light"), "#000000");
  applyPhoneAppearance("light");
  assert.equal(phone.liveCanvas, "#000000");
  assert.equal(phone.canvas, "#FFFFFF");
  const dash = fs.readFileSync(path.join(MOBILE, "src/DashboardPanel.tsx"), "utf8");
  assert.match(dash, /backgroundColor: LIVE_CANVAS/);
  const immersive = fs.readFileSync(path.join(MOBILE, "src/PhoneImmersive.tsx"), "utf8");
  assert.match(immersive, /backgroundColor: phone\.liveCanvas/);
  applyPhoneAppearance("dark");
});

test("Home Parties Live Sky Gear no longer freeze a dark-only StyleSheet palette", () => {
  const files = [
    "app/(tabs)/tonight.tsx",
    "app/party/index.tsx",
    "app/party/[id].tsx",
    "app/sky.tsx",
    "src/PhoneEquipment.tsx",
    "src/DashboardPanel.tsx",
  ];
  for (const rel of files) {
    const src = fs.readFileSync(path.join(MOBILE, rel), "utf8");
    assert.match(src, /themedSheet/, rel);
    assert.doesNotMatch(src, /StyleSheet\.create/, rel);
    assert.doesNotMatch(src, /canvas: "#101216"/, rel);
  }
  const tonight = fs.readFileSync(path.join(MOBILE, "app/(tabs)/tonight.tsx"), "utf8");
  assert.match(tonight, /phone\.canvas/);
  assert.match(tonight, /phone\.ink/);
  const dash = fs.readFileSync(path.join(MOBILE, "src/DashboardPanel.tsx"), "utf8");
  assert.match(dash, /colors\.ink/);
  assert.doesNotMatch(dash, /const T = \{/);
});

test("chat name colours meet WCAG on Light Mode white and Dark Mode canvas", () => {
  const { NAME_COLORS_LIGHT, HOST_COLOR_LIGHT, nameColor } = require("../src/chatSync") as typeof import("../src/chatSync");
  for (const color of [...NAME_COLORS_LIGHT, HOST_COLOR_LIGHT]) {
    assert.ok(contrast(color, "#FFFFFF") >= 4.5, `${color} on white`);
  }
  assert.equal(nameColor(5, true, "light"), HOST_COLOR_LIGHT);
  assert.equal(nameColor(5, true, "night"), "#FF0000");
  const chat = fs.readFileSync(path.join(MOBILE, "src/PartyChat.tsx"), "utf8");
  assert.match(chat, /placeholderTextColor=\{colors\.ink3\}/);
  assert.match(chat, /headerLabel: \{ \.\.\.type\.label, fontSize: 12, lineHeight: 16, color: colors\.ink \}/);
  assert.match(chat, /line: \{ flex: 1, fontSize: 15, lineHeight: 20, fontFamily: font\.r, color: colors\.ink \}/);
});

test("app locks landscape and the seven tabs use split landscape layouts", () => {
  const appJson = JSON.parse(fs.readFileSync(path.join(MOBILE, "app.json"), "utf8"));
  assert.equal(appJson.expo.orientation, "default");
  const home = fs.readFileSync(path.join(MOBILE, "app/(tabs)/tonight.tsx"), "utf8");
  assert.match(home, /flexDirection: "row"/);
  assert.match(home, /Your Bench/);
  assert.match(home, /Rig Status/);
  assert.match(home, /Recent Masters/);
  const gear = fs.readFileSync(path.join(MOBILE, "src/PhoneEquipment.tsx"), "utf8");
  assert.match(gear, /optical-train|OpticalTrain/);
  assert.match(gear, /flexDirection: "row"/);
  const sky = fs.readFileSync(path.join(MOBILE, "app/sky.tsx"), "utf8");
  assert.match(sky, /flexDirection: "row"/);
  const live = fs.readFileSync(path.join(MOBILE, "app/party/[id].tsx"), "utf8");
  assert.match(live, /live-dashboard-canvas/);
  assert.match(live, /dashboard-chat/);
  const tabs = fs.readFileSync(path.join(MOBILE, "src/PhoneTabBar.tsx"), "utf8");
  assert.match(tabs, /styles\.rail/);
});

test("static audit: no leftover dark card backgrounds or light-only text outside theme and canvas files", () => {
  const roots = [path.join(MOBILE, "app"), path.join(MOBILE, "src")];
  const darkBg = /backgroundColor:\s*["'](#000000|#000|#0[0-9a-fA-F]{5}|#1[0-9a-cA-C][0-9a-fA-F]{4}|#101216|#181A1F|#181a1f|#07111B|#03060a|#0b141e|#13202c|#1E2A3D)["']/;
  const lightText = /color:\s*["'](#fff|#FFF|#ffffff|#FFFFFF|#f5f5f7|#F5F5F7)["']/;
  const offenders: string[] = [];
  for (const root of roots) {
    for (const file of walk(root)) {
      const base = path.basename(file);
      if (THEME_FILES.has(base)) continue;
      if (base.startsWith("Starboard")) continue;
      const src = fs.readFileSync(file, "utf8");
      if (src.includes("StyleSheet.create") && base !== "CrossfadeStackImage.tsx" && base !== "themedStyles.ts") {
        offenders.push(`${path.relative(MOBILE, file)} still uses StyleSheet.create`);
      }
      if (!CANVAS_FILES.has(base) && darkBg.test(src)) {
        offenders.push(`${path.relative(MOBILE, file)} has a hardcoded dark background`);
      }
      if (!CANVAS_FILES.has(base) && lightText.test(src) && !/liveText|liveDot|priInk|amberInk/.test(src)) {
        // LIVE badges and accent inks may stay white on saturated fills.
        const stripped = src
          .replace(/liveText:[^\n]+/g, "")
          .replace(/liveDot:[^\n]+/g, "")
          .replace(/color: "#FFFFFF"/g, "")
          .replace(/color: "#F5F5F7"/g, "");
        if (lightText.test(stripped) || /color:\s*["']#fff["']/.test(src)) {
          if (!CANVAS_FILES.has(base)) offenders.push(`${path.relative(MOBILE, file)} has hardcoded light text`);
        }
      }
    }
  }
  assert.deepEqual(offenders, []);
});

test("Live inspector, Parties shelf, and Gear chrome stay unclipped in landscape", () => {
  const live = fs.readFileSync(path.join(MOBILE, "app/party/[id].tsx"), "utf8");
  assert.match(live, /showMute=\{!dash\}/);
  assert.match(live, /SubArrivalMuteToggle inline/);
  assert.match(live, /testID="live-quick-chat"/);
  assert.match(live, /backgroundColor: liveTab === "timeline" \? colors\.accBg : colors\.hudPill/);
  assert.match(live, /lookFit === "1:1" \? colors\.acc : colors\.hudPill/);
  const parties = fs.readFileSync(path.join(MOBILE, "app/party/index.tsx"), "utf8");
  assert.match(parties, /testID="parties-footer"/);
  assert.match(parties, /testID="tonights-parties-shelf"/);
  assert.match(parties, /flex: 1, minWidth: 180/);
  assert.match(parties, /Tonight's Parties/);
  const footerAt = parties.indexOf('testID="parties-footer"');
  const scrollEnd = parties.lastIndexOf("</ScrollView>");
  assert.ok(footerAt > 0 && footerAt < scrollEnd);
  const gear = fs.readFileSync(path.join(MOBILE, "src/PhoneEquipment.tsx"), "utf8");
  assert.match(gear, /Test Connection/);
  assert.match(gear, /Save Rig/);
  assert.match(gear, /No telescope/);
  assert.match(gear, /Not set/);
  applyResolvedPalette("dark");
  assert.equal(colors.hudPill, "#131C2B");
  assert.equal(colors.surf3, "#1A2433");
});
