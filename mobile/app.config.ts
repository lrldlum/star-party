// Static config lives in app.json; this only switches on the build variant.
//   APP_VARIANT=development  -> dev client (expo-dev-client plugin; set by the eas.json development profiles)
//   anything else            -> release: no expo-dev-client plugin, scheme or native modules (QA APK P3-D)
// Every Android build gets the env-driven release signing plugin (keystore never in the repo; see the plugin).
import type { ConfigContext, ExpoConfig } from "expo/config";
import { createRequire } from "node:module";

const { assertTestRigPhotosAllowed } = createRequire(__filename)("./tools/testRigPhotoGuard.cjs") as {
  assertTestRigPhotosAllowed: (env?: NodeJS.ProcessEnv) => void;
};

export default ({ config }: ConfigContext): ExpoConfig => {
  assertTestRigPhotosAllowed(process.env);
  const dev = process.env.APP_VARIANT === "development";
  const plugins = [...(config.plugins ?? []), "./plugins/withAndroidReleaseSigning"];
  plugins.push(dev ? "expo-dev-client" : "./plugins/withoutDevClientNative");
  return { ...config, plugins } as ExpoConfig;
};
