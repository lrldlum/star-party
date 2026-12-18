import esbuild from "esbuild";
import path from "node:path";
import { fileURLToPath } from "node:url";

const here = path.dirname(fileURLToPath(import.meta.url));
const out = process.argv[2];
const apiMock = path.join(here, "liveRoomApi.ts");

await esbuild.build({
  absWorkingDir: path.resolve(here, ".."),
  entryPoints: [path.join(here, "phone.mount.tsx")],
  bundle: true,
  outfile: out,
  format: "iife",
  platform: "browser",
  jsx: "automatic",
  loader: { ".png": "dataurl", ".webp": "dataurl", ".ttf": "dataurl", ".jpg": "dataurl" },
  alias: {
    "react-native": "react-native-web",
    "expo-router": path.join(here, "expoRouterMock.tsx"),
    "react-native-safe-area-context": path.join(here, "safeAreaStub.tsx"),
    "react-native-reanimated": path.join(here, "reanimatedStub.tsx"),
    "react-native-gesture-handler": path.join(here, "gestureStub.tsx"),
    "expo-image": path.join(here, "imageStub.mjs"),
    "expo-keep-awake": path.join(here, "expoStub.mjs"),
    "expo-status-bar": path.join(here, "expoStub.mjs"),
    "expo-font": path.join(here, "expoStub.mjs"),
    "expo-file-system": path.join(here, "expoStub.mjs"),
    "expo-secure-store": path.join(here, "expoStub.mjs"),
    "expo-modules-core": path.join(here, "expoStub.mjs"),
  },
  plugins: [
    {
      name: "phone-api",
      setup(build) {
        build.onResolve({ filter: /netinfo|react-native-community|react-native-tcp-socket|react-native-fs/ }, () => ({ path: path.join(here, "expoStub.mjs") }));
        build.onResolve({ filter: /^expo($|\/|-)/ }, (args) => {
          if (args.path === "expo-router" || args.path === "expo-image") return null;
          return { path: path.join(here, "expoStub.mjs") };
        });
        build.onResolve({ filter: /\/api$/ }, (args) => {
          if (args.importer.includes(`${path.sep}src${path.sep}`) || args.importer.includes(`${path.sep}app${path.sep}`) || args.importer.includes(`${path.sep}test${path.sep}`)) return { path: apiMock };
          return null;
        });
      },
    },
  ],
});
