// Square crop with a circle mask (rig-avatars SPEC 1.3, screen 04): drag to move, pinch to zoom, previews at 36 and
// 22 pt in the corner. Plain RN (PanResponder), no new pods. pickRigPhoto / renderCrop use the approved
// expo-image-picker + expo-image-manipulator; uploadRigPhoto posts the 1024 px JPEG.
import * as ImagePicker from "expo-image-picker";
import { ImageManipulator, SaveFormat } from "expo-image-manipulator";
import { Image as ExpoImage } from "expo-image";
import { useMemo, useRef } from "react";
import { PanResponder, Platform, StyleSheet, Text, View } from "react-native";
import { getServer, getToken } from "./api";
import { postFileWeb } from "./asiair/uploadQueue";
import { nativeUpload } from "./asiair/rn/storage";
import { baseScale, clampCrop, cropRect, outputSize, photoFormPart, PHOTO_JPEG_Q, type CropState } from "./rigPhoto";
import { colors, font } from "./theme";
import { Icon } from "./v5/ui";
import { themedSheet } from "./themedStyles";

export type PickedPhoto = { uri: string; width: number; height: number };

/** Take or choose a photo (permission prompts are the picker's). Null when cancelled or refused. */
export async function pickRigPhoto(source: "camera" | "library"): Promise<PickedPhoto | null> {
  const opts: ImagePicker.ImagePickerOptions = { mediaTypes: ["images"], quality: 1, allowsEditing: false, exif: false };
  if (source === "camera") {
    const perm = await ImagePicker.requestCameraPermissionsAsync();
    if (!perm.granted) return null;
  }
  const r = source === "camera" ? await ImagePicker.launchCameraAsync(opts) : await ImagePicker.launchImageLibraryAsync(opts);
  if (r.canceled || !r.assets?.[0]) return null;
  const a = r.assets[0];
  return { uri: a.uri, width: a.width, height: a.height };
}

/** Crop the framed square and save a <= 1024 px JPEG q85. */
export async function renderCrop(p: PickedPhoto, view: number, c: CropState): Promise<string> {
  const rect = cropRect({ imgW: p.width, imgH: p.height, view, ...c });
  const out = outputSize(rect.width);
  const ctx = ImageManipulator.manipulate(p.uri).crop(rect).resize({ width: out, height: out });
  const img = await ctx.renderAsync();
  const saved = await img.saveAsync({ compress: PHOTO_JPEG_Q, format: SaveFormat.JPEG });
  return saved.uri;
}

/** POST /api/me/rigs/{id}/photo (multipart "file"); returns the rig with its new photo urls. Native: expo-file-system's
 * multipart upload from the saved JPEG (never fetch + FormData {uri}: expo/fetch rejects it). Web: a Blob part. */
export async function uploadRigPhoto(rigId: number, jpegUri: string) {
  const server = await getServer();
  const token = await getToken();
  const url = `${server}/api/me/rigs/${rigId}/photo`;
  const headers: Record<string, string> = token ? { Authorization: `Bearer ${token}` } : {};
  let r: { status: number; body: string };
  if (Platform.OS === "web") {
    const blob = await (await fetch(jpegUri, { credentials: "omit" })).blob(); // a blob: URL from the manipulator
    r = await postFileWeb(url, blob, "rig.jpg", headers);
  } else {
    const part = photoFormPart(jpegUri);
    r = await nativeUpload({ url, fileUri: part.uri, fieldName: "file", mimeType: part.type, fields: {}, headers });
  }
  let body: any = {};
  try { body = r.body ? JSON.parse(r.body) : {}; } catch { /* not JSON */ }
  if (r.status < 200 || r.status >= 300) throw new Error(body?.detail || `Photo upload failed (${r.status})`);
  return body;
}

export function PhotoCropper({ photo, size, value, onChange, testID = "photo-cropper" }: {
  photo: PickedPhoto; size: number; value: CropState; onChange: (c: CropState) => void; testID?: string;
}) {
  const start = useRef({ c: value, dist: 0 });
  const cur = useRef(value);
  cur.current = value;
  const pan = useMemo(() => PanResponder.create({
    onStartShouldSetPanResponder: () => true,
    onMoveShouldSetPanResponder: () => true,
    onPanResponderGrant: (e) => { start.current = { c: cur.current, dist: touchDist(e.nativeEvent.touches) }; },
    onPanResponderMove: (e, g) => {
      const t = e.nativeEvent.touches;
      const s0 = start.current;
      let scale = s0.c.scale;
      if (t.length >= 2) {
        const d = touchDist(t);
        if (!s0.dist) start.current.dist = d;
        else scale = s0.c.scale * (d / s0.dist);
      }
      onChange(clampCrop({ imgW: photo.width, imgH: photo.height, view: size, scale, tx: s0.c.tx + g.dx, ty: s0.c.ty + g.dy }));
    },
  }), [photo.width, photo.height, size, onChange]);
  const k = baseScale(photo.width, photo.height, size) * value.scale;
  const w = photo.width * k, h = photo.height * k;
  const img = { position: "absolute" as const, width: w, height: h, left: (size - w) / 2 + value.tx, top: (size - h) / 2 + value.ty };
  return (
    <View style={{ width: size, height: size, alignSelf: "center" }} {...pan.panHandlers} testID={testID}
      accessibilityLabel="Pinch and drag to frame your rig">
      <View style={{ width: size, height: size, overflow: "hidden" }}>
        <ExpoImage source={{ uri: photo.uri }} style={img} contentFit="fill" />
        <View style={[StyleSheet.absoluteFill, st.dim]} pointerEvents="none" />
        <View style={[st.circle, { width: size, height: size, borderRadius: size / 2 }]} pointerEvents="none">
          <View style={{ width: size, height: size, borderRadius: size / 2, overflow: "hidden" }}>
            <ExpoImage source={{ uri: photo.uri }} style={img} contentFit="fill" />
            {[1, 2].map((i) => <View key={`v${i}`} style={[st.grid, { left: (size * i) / 3, top: 0, bottom: 0, width: StyleSheet.hairlineWidth }]} />)}
            {[1, 2].map((i) => <View key={`h${i}`} style={[st.grid, { top: (size * i) / 3, left: 0, right: 0, height: StyleSheet.hairlineWidth }]} />)}
          </View>
        </View>
      </View>
    </View>
  );
}

/** The 36 + 22 pt previews of the framed avatar (top-right of 04). */
export function CropPreviews({ photo, value, view }: { photo: PickedPhoto; value: CropState; view: number }) {
  return (
    <View style={st.previews} pointerEvents="none" testID="crop-previews">
      <View style={{ flexDirection: "row", gap: 8, alignItems: "center" }}>
        {[36, 22].map((sz) => {
          const k = baseScale(photo.width, photo.height, view) * value.scale * (sz / view);
          const w = photo.width * k, h = photo.height * k;
          return (
            <View key={sz} style={{ width: sz, height: sz, borderRadius: sz / 2, overflow: "hidden", borderWidth: 1, borderColor: colors.hair }}>
              <ExpoImage source={{ uri: photo.uri }} contentFit="fill"
                style={{ position: "absolute", width: w, height: h, left: (sz - w) / 2 + value.tx * (sz / view), top: (sz - h) / 2 + value.ty * (sz / view) }} />
            </View>
          );
        })}
      </View>
      <Text style={st.prevText}>36 · 22 pt</Text>
    </View>
  );
}

export function CropHint() {
  return (
    <View style={st.hint}><Icon name="pinch" size={14} color={colors.ink} /><Text style={st.hintText}>Pinch & drag to frame your rig</Text></View>
  );
}

function touchDist(t: readonly { pageX: number; pageY: number }[]) {
  return t.length >= 2 ? Math.hypot(t[0].pageX - t[1].pageX, t[0].pageY - t[1].pageY) : 0;
}

const st = themedSheet(() => ({
  dim: { backgroundColor: "rgba(4,8,14,0.55)" },
  circle: { position: "absolute", left: 0, top: 0, borderWidth: 2, borderColor: "rgba(255,255,255,0.9)", overflow: "hidden" },
  grid: { position: "absolute", backgroundColor: "rgba(255,255,255,0.35)" },
  previews: { position: "absolute", right: 12, top: 12, alignItems: "center", gap: 4 },
  prevText: { color: colors.ink2, fontFamily: font.sb, fontSize: 11, backgroundColor: colors.hud, paddingHorizontal: 8, paddingVertical: 2, borderRadius: 8, overflow: "hidden" },
  hint: { flexDirection: "row", alignItems: "center", gap: 6, backgroundColor: colors.hud, borderRadius: 14, paddingHorizontal: 10, height: 28 },
  hintText: { color: colors.ink, fontFamily: font.sb, fontSize: 13 },
}));
