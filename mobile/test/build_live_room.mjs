import esbuild from "esbuild";
import path from "node:path";
import { fileURLToPath } from "node:url";

const here = path.dirname(fileURLToPath(import.meta.url));
const out = process.argv[2];
if (!out) {
  console.error("usage: node build_live_room.mjs <outfile>");
  process.exit(1);
}

const apiMock = path.join(here, "liveRoomApi.ts");

await esbuild.build({
  absWorkingDir: path.resolve(here, ".."),
  entryPoints: [path.join(here, "liveRoom.mount.tsx")],
  bundle: true,
  outfile: out,
  format: "iife",
  platform: "browser",
  jsx: "automatic",
  alias: {
    "react-native": "react-native-web",
    "expo-router": path.join(here, "expoRouterMock.tsx"),
  },
  resolveExtensions: [".web.tsx", ".web.ts", ".web.jsx", ".web.js", ".tsx", ".ts", ".jsx", ".js", ".css", ".json"],
  plugins: [
    {
      name: "live-room-api",
      setup(build) {
        build.onResolve({ filter: /\/api$/ }, (args) => {
          if (args.importer.endsWith("liveRoom.mount.tsx") || args.importer.includes("node_modules")) return null;
          if (args.importer.includes(`${path.sep}src${path.sep}`)) return { path: apiMock };
          return null;
        });
      },
    },
  ],
});
