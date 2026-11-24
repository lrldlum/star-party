// Release signing for local (no-EAS) Android builds. The keystore and password are NEVER in the repo: Gradle reads
// them from the environment at build time.
//   STARPARTY_KEYSTORE_PATH      path to the release keystore (required for assemble/bundle/packageRelease)
//   STARPARTY_KEYSTORE_PASSWORD  store password (required)
//   STARPARTY_KEY_ALIAS          default "starparty"
//   STARPARTY_KEY_PASSWORD       default = STARPARTY_KEYSTORE_PASSWORD
//   STARPARTY_KEYSTORE_TYPE      default "pkcs12"
// A release package/assemble/bundle task without STARPARTY_KEYSTORE_PATH fails instead of silently signing with the
// debug key, unless STARPARTY_ALLOW_DEBUG_SIGNING=1. Debug builds are unchanged.
const { withAppBuildGradle, withGradleProperties } = require("expo/config-plugins");

const MARK = "// starparty-release-signing";

function patchBuildGradle(src) {
  if (src.includes(MARK)) return src;
  const sc = "    signingConfigs {\n        debug {";
  if (!src.includes(sc)) throw new Error("withAndroidReleaseSigning: signingConfigs.debug block not found in app/build.gradle");
  src = src.replace(sc, `    signingConfigs {
        ${MARK}
        release {
            def ks = System.getenv('STARPARTY_KEYSTORE_PATH')
            if (ks) {
                storeFile file(ks)
                storePassword System.getenv('STARPARTY_KEYSTORE_PASSWORD')
                keyAlias System.getenv('STARPARTY_KEY_ALIAS') ?: 'starparty'
                keyPassword System.getenv('STARPARTY_KEY_PASSWORD') ?: System.getenv('STARPARTY_KEYSTORE_PASSWORD')
                storeType System.getenv('STARPARTY_KEYSTORE_TYPE') ?: 'pkcs12'
            }
        }
        debug {`);
  const rel = src.indexOf("        release {\n            // Caution!");
  if (rel < 0) throw new Error("withAndroidReleaseSigning: buildTypes.release block not found");
  const line = "signingConfig signingConfigs.debug";
  const j = src.indexOf(line, rel);
  if (j < 0) throw new Error("withAndroidReleaseSigning: release signingConfig line not found");
  src = src.slice(0, j) + "signingConfig System.getenv('STARPARTY_KEYSTORE_PATH') ? signingConfigs.release : signingConfigs.debug" + src.slice(j + line.length);
  src += `
${MARK}: refuse to package a release with the debug key by accident
gradle.taskGraph.whenReady { graph ->
    def releasePackaging = graph.allTasks.any { it.project.name == 'app' && it.name ==~ /(assemble|bundle|package)Release/ }
    if (releasePackaging && !System.getenv('STARPARTY_KEYSTORE_PATH') && System.getenv('STARPARTY_ALLOW_DEBUG_SIGNING') != '1') {
        throw new GradleException("Release signing: set STARPARTY_KEYSTORE_PATH and STARPARTY_KEYSTORE_PASSWORD (or STARPARTY_ALLOW_DEBUG_SIGNING=1 for a throwaway debug-signed build)")
    }
}
`;
  return src;
}

module.exports = function withAndroidReleaseSigning(config) {
  config = withAppBuildGradle(config, (c) => {
    c.modResults.contents = patchBuildGradle(c.modResults.contents);
    return c;
  });
  // R8/Hermes release builds of this app need more than the template's 2 GB heap.
  config = withGradleProperties(config, (c) => {
    const p = c.modResults.find((i) => i.type === "property" && i.key === "org.gradle.jvmargs");
    if (p) p.value = "-Xmx4096m -XX:MaxMetaspaceSize=1024m";
    return c;
  });
  return config;
};
module.exports.patchBuildGradle = patchBuildGradle;
