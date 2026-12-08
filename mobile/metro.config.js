// Keep the default rig pictures out of the web bundle and out of any native
// production bundle that does not set EXPO_PUBLIC_DEFAULT_RIG_PHOTO=1 with an
// allowed profile (EAS preview) or ALLOW_TEST_RIG_PHOTOS=1.
const { getDefaultConfig } = require("expo/metro-config");
const path = require("path");
const { assertMetroAllowsTestPhotos } = require("./tools/testRigPhotoGuard.cjs");

const config = getDefaultConfig(__dirname);
const includeTestPhotos = process.env.EXPO_PUBLIC_DEFAULT_RIG_PHOTO === "1";
const stub = path.resolve(__dirname, "src/defaultRigPhotoAssets.stub.ts");

const previous = config.resolver.resolveRequest;
config.resolver.resolveRequest = (context, moduleName, platform) => {
  const name = String(moduleName).replace(/\\/g, "/");
  if (name.includes("defaultRigPhotoAssets.impl")) {
    // Web always stubs (photos must never ship in the web export). Native
    // production bundles throw if the flag is on without preview or allow.
    if (platform !== "web") assertMetroAllowsTestPhotos(process.env);
    if (platform === "web" || !includeTestPhotos) {
      return { type: "sourceFile", filePath: stub };
    }
  }
  if (previous) return previous(context, moduleName, platform);
  return context.resolveRequest(context, moduleName, platform);
};

module.exports = config;
