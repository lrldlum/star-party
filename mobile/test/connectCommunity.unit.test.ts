import test from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { CONNECT_DEVICES, deviceIndex, readLastDevice, writeLastDevice } from "../src/connectDevices";
import { SAMPLE_POSTS, sortCommunityPosts } from "../src/communityFeed";
import { isPortraitPath } from "../src/orientationPaths";

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const read = (rel: string) => fs.readFileSync(path.join(ROOT, rel), "utf8");

test("connect carousel lists ASIAIR, network share, Seestar, and Other / folder", () => {
  const ids = CONNECT_DEVICES.map((item) => item.id);
  assert.deepEqual(ids, ["asiair", "smb", "seestar", "other"]);
  assert.equal(deviceIndex("seestar") > 0, true);
  assert.equal(CONNECT_DEVICES.length, 4);
});

test("connect hero art is bundled as ~800px WebP under 150 KB", () => {
  const files = ["asiair_box.webp", "network_share.webp", "smart_scope.webp", "generic_camera.webp"];
  const art = read("src/DeviceArt.tsx");
  for (const file of files) {
    const full = path.join(ROOT, "assets/connect", file);
    const bytes = fs.readFileSync(full);
    assert.equal(bytes.subarray(0, 4).toString("ascii"), "RIFF");
    assert.equal(bytes.subarray(8, 12).toString("ascii"), "WEBP");
    assert.ok(bytes.length < 150 * 1024, `${file} is ${bytes.length} bytes`);
    assert.match(art, new RegExp(file.replace(".", "\\.")));
    assert.equal(bytes.subarray(12, 16).toString("ascii"), "VP8X", file);
    const width = 1 + bytes.readUIntLE(24, 3);
    const height = 1 + bytes.readUIntLE(27, 3);
    assert.equal(width, 800, file);
    assert.ok(height >= 560 && height <= 640, `${file} height ${height}`);
  }
  assert.doesNotMatch(art, /assets\/connect\/.+\.png/);
});

test("last-used connect device is remembered", () => {
  const memory = new Map<string, string>();
  const store = { getItem: (key: string) => memory.get(key) ?? null, setItem: (key: string, value: string) => { memory.set(key, value); } };
  writeLastDevice("seestar", store);
  assert.equal(readLastDevice(store), "seestar");
});

test("Connect, Me, and Community stay portrait; live view stays landscape", () => {
  assert.equal(isPortraitPath("/"), true);
  assert.equal(isPortraitPath("/connect"), true);
  assert.equal(isPortraitPath("/me"), true);
  assert.equal(isPortraitPath("/community/sample-1"), true);
  assert.equal(isPortraitPath("/party/1"), false);
  assert.match(read("src/landscapeLock.ts"), /lockPortrait/);
  assert.match(read("app/_layout.tsx"), /lockForPath/);
  assert.match(read("app/index.tsx"), /\/connect/);
  assert.match(read("app/party/[id].tsx"), /router.replace\("\/connect"\)/);
});

test("community feed sorts Top and New and labels sample posts", () => {
  const top = sortCommunityPosts(SAMPLE_POSTS, "top");
  const newest = sortCommunityPosts(SAMPLE_POSTS, "new");
  assert.equal(top[0].likes >= top[1].likes, true);
  assert.equal(Date.parse(newest[0].createdAt) >= Date.parse(newest[1].createdAt), true);
  assert.equal(SAMPLE_POSTS.every((post) => post.sample), true);
  assert.match(read("app/community/index.tsx"), /SAMPLE/);
  assert.match(read("src/CommunityPrompt.tsx"), /Post to Community/);
  assert.match(read("../docs/community-plan.md"), /community_posts/);
  assert.match(read("../docs/community-plan.md"), /community_post_members/);
  assert.match(read("app/me.tsx"), /Tagged in/);
  assert.match(read("app/community/index.tsx"), /COMMUNITY_IMAGES/);
  assert.doesNotMatch(read("src/PhoneTabBar.tsx"), /tab-calibration/);
});
