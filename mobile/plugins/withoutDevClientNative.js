// Release builds (APP_VARIANT != development) leave expo-dev-client out entirely (QA APK 1b99cdf P3-D): app.config.ts
// drops its config plugin (no exp+stacktogether scheme), and this plugin keeps Expo autolinking from linking the
// dev launcher/menu stub packages into the Android build.
// Expo prebuild still auto-applies expo-dev-client as a "legacy" plugin whenever the package is installed, which adds
// the exp+<slug> scheme; user plugins' manifest mods run after those, so this strips it again.
const { withSettingsGradle, withAndroidManifest } = require("expo/config-plugins");

const DEV_PACKAGES = ["expo-dev-client", "expo-dev-launcher", "expo-dev-menu", "expo-dev-menu-interface"];
const MARK = "// starparty-release: no expo-dev-* modules";

function stripExpScheme(manifest) {
  for (const activity of manifest.manifest.application?.[0]?.activity ?? []) {
    for (const filter of activity["intent-filter"] ?? []) {
      if (filter.data) filter.data = filter.data.filter((d) => !String(d.$?.["android:scheme"] ?? "").startsWith("exp+"));
    }
  }
  return manifest;
}

module.exports = function withoutDevClientNative(config) {
  config = withAndroidManifest(config, (c) => {
    c.modResults = stripExpScheme(c.modResults);
    return c;
  });
  return withSettingsGradle(config, (c) => {
    let s = c.modResults.contents;
    if (!s.includes(MARK)) {
      const anchor = "expoAutolinking.useExpoModules()";
      if (!s.includes(anchor)) throw new Error("withoutDevClientNative: expoAutolinking.useExpoModules() not found in settings.gradle");
      s = s.replace(anchor, `${MARK}\nexpoAutolinking.exclude = ${JSON.stringify(DEV_PACKAGES)}\n${anchor}`);
    }
    c.modResults.contents = s;
    return c;
  });
};
module.exports.DEV_PACKAGES = DEV_PACKAGES;
module.exports.stripExpScheme = stripExpScheme;
