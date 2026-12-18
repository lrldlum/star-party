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
  alias: {
    "react-native": "react-native-web",
    "expo-router": path.join(here, "expoRouterMock.tsx"),
  },
  plugins: [
    {
      name: "phone-api",
      setup(build) {
        build.onResolve({ filter: /\/api$/ }, (args) => {
          if (args.importer.includes(`${path.sep}src${path.sep}`) || args.importer.includes(`${path.sep}test${path.sep}`)) return { path: apiMock };
          return null;
        });
      },
    },
  ],
});
