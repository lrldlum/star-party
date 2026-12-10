// Create / edit one rig: the rig photo (= your avatar, rig-avatars 04: crop to a circle, 36/22 pt previews),
// searchable presets for camera and telescope, or type your own; filter; live optics; "Use as my avatar".
import { router, Stack, useLocalSearchParams } from "expo-router";
import { useEffect, useState } from "react";
import { Platform, Pressable, ScrollView, StyleSheet, Switch, Text, TextInput, useWindowDimensions, View } from "react-native";
import { CropHint, CropPreviews, PhotoCropper, pickRigPhoto, renderCrop, uploadRigPhoto, type PickedPhoto } from "../../src/PhotoCropper";
import { RigAvatar } from "../../src/RigAvatar";
import type { CropState } from "../../src/rigPhoto";
import { Icon } from "../../src/v5/ui";
import { api } from "../../src/api";
import { blankRig, fovText, rigErrors, rigOptics, type RigSpec, withCamera, withTelescope } from "../../src/rigs";
import { colors as theme, font } from "../../src/theme";
import { isDesktopHostShell } from "../../src/hosting";
import { withV5 } from "../../src/v5/withV5";
import { initialRigSave, saveRigFlow, type RigSaveState } from "../../src/rigSave";
import { CalibrationPicker } from "../../src/CalibrationPicker";
import { useBottomPad } from "../../src/v5/ui";

const colors = {
  ...theme, bg: "#080f1c", sheet: "#111d2b", glass: "#111d2b", glass2: "#111d2b",
  field: "#080f1c", fieldLine: "#687f98", line: "#304257", line2: "#687f98",
  ink: "#f2f6fc", muted: "#a8b7ca", acc: "#21dce8", amber: "#21dce8", amberInk: "#080f1c",
};

type Kind = "camera" | "telescope" | "mount" | "reducer";

function RigEditor() {
  const { id, photo: photoParam, from, calibration } = useLocalSearchParams<{ id?: string; photo?: string; from?: string; calibration?: string }>();
  const desktop = isDesktopHostShell();
  const title = id ? "Edit rig" : "New rig";
  const [spec, setSpec] = useState<RigSpec>(blankRig());
  const [saved, setSaved] = useState<{ photo?: any; blurhash?: string | null; is_default?: boolean } | null>(null);
  const [picked, setPicked] = useState<PickedPhoto | null>(null);
  const [crop, setCrop] = useState<CropState>({ scale: 1, tx: 0, ty: 0 });
  const [avatar, setAvatar] = useState(true);
  const win = useWindowDimensions();
  const cropSize = Math.max(100, Math.min(240, win.width - 120));
  const [search, setSearch] = useState<{ kind: Kind; q: string } | null>(null);
  const [hits, setHits] = useState<any[]>([]);
  const [error, setError] = useState("");
  const [saving, setSaving] = useState(false);
  const bpad = useBottomPad();
  const [saveState, setSaveState] = useState<RigSaveState>(() => initialRigSave(id ? Number(id) : null));

  useEffect(() => {
    if (id) api(`/api/me/rigs/${id}`).then((r) => { setSpec(r); setSaved({ photo: r.photo, blurhash: r.blurhash, is_default: r.is_default }); setAvatar(!!r.is_default); }).catch((e) => setError(e.message));
  }, [id]);
  useEffect(() => {
    if (photoParam === "camera" || photoParam === "library") void choose(photoParam);
  }, [photoParam]);

  async function choose(src: "camera" | "library") {
    try {
      const p = await pickRigPhoto(src);
      if (p) { setPicked(p); setCrop({ scale: 1, tx: 0, ty: 0 }); }
    } catch (e) {
      setError(e instanceof Error ? e.message : "Could not open the photo.");
    }
  }
  useEffect(() => {
    if (!search) return;
    const t = setTimeout(() => {
      api(`/api/rigs/presets?kind=${search.kind}&q=${encodeURIComponent(search.q)}`).then((p) => setHits(p[search.kind] || [])).catch(() => setHits([]));
    }, 150);
    return () => clearTimeout(t);
  }, [search]);

  const errs = rigErrors(spec);
  const optics = rigOptics(spec);
  const num = (v: string) => (v.trim() === "" ? 0 : Number(v.replace(",", ".")));

  function pick(p: any) {
    if (!search) return;
    if (search.kind === "camera") setSpec(withCamera(spec, p));
    if (search.kind === "telescope") setSpec(withTelescope(spec, p));
    if (search.kind === "mount") setSpec({ ...spec, mount: { model: p.model } });
    if (search.kind === "reducer") setSpec({ ...spec, reducer: { model: p.model, factor: p.factor } });
    setSearch(null);
  }

  async function save(openCalibration = false) {
    setSaving(true);
    setError("");
    try {
      // QA 9b3ee71 B2: keep the rig id after the first successful save; a retry re-sends only what failed.
      const r = await saveRigFlow(saveState, spec, { hasPhoto: !!picked, makeDefault: avatar && !saved?.is_default, existing: !!id }, {
        createRig: (b) => api("/api/me/rigs", { method: "POST", body: JSON.stringify(b) }),
        updateRig: (rid, b) => api(`/api/me/rigs/${rid}`, { method: "PUT", body: JSON.stringify(b) }),
        uploadPhoto: async (rid) => uploadRigPhoto(rid, await renderCrop(picked!, cropSize, crop)),
        makeDefault: (rid) => api(`/api/me/rigs/${rid}/default`, { method: "POST" }),
      });
      setSaveState(r.state);
      if (r.ok && openCalibration) router.replace({ pathname: "/profile/rig",
        params: { id: String(r.state.rigId), from: from ?? "equipment", calibration: "1" } });
      else if (r.ok) leave();
      else setError(r.error ?? "Could not save the rig.");
    } catch (e) {
      setError(e instanceof Error ? e.message : "Could not save the rig.");
    } finally {
      setSaving(false);
    }
  }

  function renderPicker({ kind, title, value }: { kind: Kind; title: string; value: string }) {
    const open = search?.kind === kind;
    return (
      <>
        <Text style={s.label}>{title}</Text>
        <Pressable style={[s.input, s.pickRow]} onPress={() => setSearch(open ? null : { kind, q: "" })} accessibilityRole="button">
          <Text style={{ fontFamily: font.r, color: value ? colors.ink : colors.muted, flex: 1 }}>{value || `Search ${title.toLowerCase()} presets…`}</Text>
          <Text style={{ fontFamily: font.r, color: colors.teal }}>{open ? "Close" : "Search"}</Text>
        </Pressable>
        {open ? (
          <View style={s.searchBox}>
            <TextInput style={s.input} autoFocus placeholder={kind === "camera" ? "e.g. 2600MC" : kind === "telescope" ? "e.g. Newtonian 600" : "Search"}
              placeholderTextColor={colors.muted} value={search!.q} onChangeText={(q) => setSearch({ kind, q })} />
            {hits.slice(0, 6).map((h) => (
              <Pressable key={h.model} style={s.hit} onPress={() => pick(h)} accessibilityRole="button">
                <Text style={s.hitText}>{h.model}</Text>
                <Text style={s.hint}>{kind === "camera" ? `${h.color.toUpperCase()} · ${h.pixel_um} µm · ${h.width_px}×${h.height_px}` : kind === "telescope" ? `${h.aperture_mm} mm · ${h.focal_mm} mm · f/${(h.focal_mm / h.aperture_mm).toFixed(1)}` : kind === "reducer" ? `${h.factor}×` : ""}</Text>
              </Pressable>
            ))}
            <Text style={s.hint}>Not listed? Close and type your own values below.</Text>
          </View>
        ) : null}
      </>
    );
  }

  function leave() {
    if (router.canGoBack()) router.back();
    else router.replace(from === "equipment" || desktop ? "/asiair" : "/profile");
  }

  if (Platform.OS === "web" && id && calibration) return (
    <ScrollView style={s.screen} contentContainerStyle={{ paddingBottom: 60 }}>
      <Stack.Screen options={{ title: "Calibration", headerShown: !desktop }} />
      <View style={s.content}>
        <View style={s.heading}>
          <Pressable testID="rig-calibration-back" onPress={leave} accessibilityRole="button" style={s.back}><Text style={s.retakeText}>‹ Back</Text></Pressable>
          <Text style={s.title} accessibilityRole="header">Rig calibration</Text>
        </View>
        {saved && <>
          <Text style={s.avatarTitle}>{spec.name}</Text>
          <CalibrationPicker key={id} rigId={Number(id)} initialFilter={spec.filter?.model ?? ""} />
        </>}
        {!!error && <Text style={s.toastText} accessibilityRole="alert">{error}</Text>}
      </View>
    </ScrollView>
  );

  return (
    <View style={{ flex: 1, backgroundColor: colors.bg }}>
    <ScrollView style={s.screen} testID="starboard-rig-scroll" contentContainerStyle={{ paddingBottom: 60 }} keyboardShouldPersistTaps="handled" scrollEnabled={!picked}>
      <Stack.Screen options={{ title, headerShown: !desktop, headerRight: () => (
        <Pressable onPress={() => void save()} disabled={Object.keys(errs).length > 0 || saving} hitSlop={10} accessibilityRole="button" testID="rig-save-header" style={{ height: 44, justifyContent: "center", flexShrink: 0 }}>
          <Text style={{ color: colors.acc, fontFamily: font.sb, fontSize: 17, opacity: Object.keys(errs).length > 0 || saving ? 0.4 : 1 }}>Save</Text>
        </Pressable>
      ) }} />
      <View style={s.content}>
      {desktop && <View style={s.heading}>
        <Pressable onPress={leave} accessibilityRole="button" style={s.back}><Text style={s.retakeText}>‹ Back</Text></Pressable>
        <Text accessibilityRole="header" style={s.title}>{title}</Text>
      </View>}
      <View style={s.photoBox} testID="rig-photo">
        {picked ? (
          <>
            <PhotoCropper photo={picked} size={cropSize} value={crop} onChange={setCrop} />
            <CropPreviews photo={picked} value={crop} view={cropSize} />
            <View style={s.photoBar}>
              <CropHint />
              <Pressable style={s.retake} onPress={() => choose("camera")} accessibilityRole="button" testID="rig-photo-retake">
                <Icon name="retry" size={14} color={colors.acc} /><Text style={s.retakeText}>Retake</Text>
              </Pressable>
            </View>
          </>
        ) : (
          <View style={{ alignItems: "center", gap: 12 }}>
            <RigAvatar name={spec.name || "Rig"} photo={saved?.photo} blurhash={saved?.blurhash} size={cropSize * 0.6} ring={colors.line2} ringGap={3} />
            <View style={{ flexDirection: "row", gap: 10 }}>
              <Pressable style={s.photoBtn} onPress={() => choose("camera")} accessibilityRole="button" testID="rig-photo-take">
                <Icon name="camera" size={16} color={colors.acc} /><Text style={[s.photoBtnText, { color: colors.acc }]}>Take photo</Text>
              </Pressable>
              <Pressable style={s.photoBtn} onPress={() => choose("library")} accessibilityRole="button" testID="rig-photo-choose">
                <Icon name="layers" size={16} color={colors.ink} /><Text style={s.photoBtnText}>Choose photo</Text>
              </Pressable>
            </View>
            <Text style={s.hint}>{saved?.photo ? "This photo is your rig's avatar." : "No photo? We'll use a badge like the one above."}</Text>
          </View>
        )}
      </View>
      <Field label="Rig name" keyboard="default" value={spec.name} onChange={(v) => setSpec({ ...spec, name: v })} err={spec.name ? errs.name : undefined} />
      <Text style={s.section}>Camera</Text>
      {renderPicker({ kind: "camera", title: "Camera", value: spec.camera.model })}
      <View style={s.seg}>
        {(["osc", "mono"] as const).map((c) => (
          <Pressable key={c} style={[s.segBtn, spec.camera.color === c && s.segOn]} onPress={() => setSpec({ ...spec, camera: { ...spec.camera, color: c } })} accessibilityRole="radio" accessibilityState={{ checked: spec.camera.color === c }}>
            <Text style={[s.segText, spec.camera.color === c && s.segTextOn]}>{c === "osc" ? "One-shot color" : "Mono"}</Text>
          </Pressable>
        ))}
      </View>
      <View style={s.row}>
        <Field label="Pixel size" unit="µm" value={spec.camera.pixel_um ? String(spec.camera.pixel_um) : ""} onChange={(v) => setSpec({ ...spec, camera: { ...spec.camera, pixel_um: num(v) } })} err={spec.camera.pixel_um ? errs.pixel : undefined} />
        <Field label="Width" unit="px" value={spec.camera.width_px ? String(spec.camera.width_px) : ""} onChange={(v) => setSpec({ ...spec, camera: { ...spec.camera, width_px: num(v), sensor_w_mm: undefined } })} />
        <Field label="Height" unit="px" value={spec.camera.height_px ? String(spec.camera.height_px) : ""} onChange={(v) => setSpec({ ...spec, camera: { ...spec.camera, height_px: num(v), sensor_h_mm: undefined } })} />
      </View>
      <Text style={s.section}>Telescope</Text>
      {renderPicker({ kind: "telescope", title: "Telescope", value: spec.telescope.model })}
      <View style={s.row}>
        <Field label="Aperture" unit="mm" value={spec.telescope.aperture_mm ? String(spec.telescope.aperture_mm) : ""} onChange={(v) => setSpec({ ...spec, telescope: { ...spec.telescope, aperture_mm: num(v) } })} err={spec.telescope.aperture_mm ? errs.aperture : undefined} />
        <Field label="Focal length" unit="mm" value={spec.telescope.focal_mm ? String(spec.telescope.focal_mm) : ""} onChange={(v) => setSpec({ ...spec, telescope: { ...spec.telescope, focal_mm: num(v) } })} err={spec.telescope.focal_mm ? errs.focal : undefined} />
      </View>
      {renderPicker({ kind: "mount", title: "Mount", value: spec.mount.model })}
      <Text style={s.label}>Filter</Text>
      <TextInput style={s.input} value={spec.filter?.model ?? ""} placeholder="Add filter (optional)" placeholderTextColor={colors.muted}
        onChangeText={(v) => setSpec({ ...spec, filter: v.trim() ? { model: v } : null })} accessibilityLabel="Filter" testID="rig-filter" />
      {renderPicker({ kind: "reducer", title: "Reducer / flattener", value: `${spec.reducer.model || "None"}${spec.reducer.factor !== 1 ? ` · ${spec.reducer.factor}×` : ""}` })}
      <Text style={s.label}>Binning</Text>
      <View style={s.seg}>
        {[1, 2, 3, 4].map((b) => (
          <Pressable key={b} style={[s.segBtn, spec.binning === b && s.segOn]} onPress={() => setSpec({ ...spec, binning: b })} accessibilityRole="radio" accessibilityState={{ checked: spec.binning === b }}>
            <Text style={[s.segText, spec.binning === b && s.segTextOn]}>{b}×{b}</Text>
          </Pressable>
        ))}
      </View>
      <View style={s.card}>
        <Text style={s.kicker}>COMPUTED</Text>
        {optics ? (
          <View style={s.stats}>
            <Stat v={`${optics.effective_focal_mm.toFixed(0)} mm`} l="Effective focal" />
            <Stat v={`f/${optics.f_ratio.toFixed(1)}`} l="f-ratio" />
            <Stat v={`${optics.image_scale_arcsec_px.toFixed(2)}″/px`} l="Image scale" />
            <Stat v={fovText(optics)} l="Field of view" />
          </View>
        ) : <Text style={s.hint}>Fill in the camera and telescope to see focal length, f-ratio, arcsec per pixel and field of view.</Text>}
      </View>
      <View style={s.avatarRow} testID="rig-use-avatar">
        <View style={{ flex: 1 }}>
          <Text style={s.avatarTitle}>Use as my avatar</Text>
          <Text style={s.hint}>Shown on party cards, chat and the header</Text>
        </View>
        <Switch value={avatar} onValueChange={setAvatar} trackColor={{ true: colors.acc, false: colors.surf3 }} accessibilityLabel="Use as my avatar" />
      </View>
      <Pressable style={[s.primary, (Object.keys(errs).length > 0 || saving) && { opacity: 0.5 }]} disabled={Object.keys(errs).length > 0 || saving} onPress={() => void save()} accessibilityRole="button">
        <Text style={s.primaryText}>{saving ? "Saving…" : id ? "Save rig" : "Add rig"}</Text>
      </Pressable>
      {Platform.OS === "web" && <Pressable style={s.retake}
        disabled={Object.keys(errs).length > 0 || saving} onPress={() => void save(true)} accessibilityRole="button">
        <Text style={s.retakeText}>Save and set calibration</Text>
      </Pressable>}
      </View>
    </ScrollView>
    {/* QA 9b3ee71 B2: the save error is a toast pinned above the bottom edge, visible on an 844 pt screen. */}
    {error ? (
      <View style={[s.toast, { bottom: bpad }]} testID="rig-save-error" accessibilityLiveRegion="polite" accessibilityRole="alert">
        <Icon name="alertc" size={16} color={colors.warn} />
        <Text style={s.toastText}>{error}</Text>
        <Pressable onPress={() => setError("")} hitSlop={10} accessibilityRole="button" accessibilityLabel="Dismiss"><Icon name="x" size={14} color={colors.ink3} /></Pressable>
      </View>
    ) : null}
    </View>
  );
}

function Field({ label, value, onChange, err, unit, keyboard = "decimal-pad" }: {
  label: string; value: string; onChange: (value: string) => void;
  err?: string; unit?: string; keyboard?: "default" | "decimal-pad";
}) {
  const [draft, setDraft] = useState<string | null>(null);
  return (
    <View style={{ flex: 1, minWidth: 0 }}>
      <Text style={s.label}>{label}{unit ? ` (${unit})` : ""}</Text>
      <TextInput
        style={[s.input, err && s.inputErr]} value={draft ?? value} keyboardType={keyboard}
        onChangeText={(text) => { setDraft(text); onChange(text); }}
        onBlur={() => setDraft(null)} placeholderTextColor={colors.muted} accessibilityLabel={label}
      />
      {err ? <Text style={s.err}>{err}</Text> : null}
    </View>
  );
}

function Stat({ v, l }: { v: string; l: string }) {
  return (
    <View style={s.stat}>
      <Text style={s.statV}>{v}</Text>
      <Text style={s.statL}>{l}</Text>
    </View>
  );
}

const s = StyleSheet.create({
  toast: { position: "absolute", left: 16, right: 16, flexDirection: "row", alignItems: "center", gap: 10, padding: 12, borderRadius: 14,
    backgroundColor: colors.sheet, borderWidth: 1, borderColor: "rgba(246,203,98,0.6)" },
  toastText: { flex: 1, color: colors.ink, fontFamily: font.sb, fontSize: 13.5, lineHeight: 18 },
  screen: { flex: 1, padding: 16 },
  content: { width: "100%", maxWidth: 780, alignSelf: "center" },
  heading: { gap: 8, marginBottom: 16 },
  back: { alignSelf: "flex-start", justifyContent: "center", minHeight: 44, paddingHorizontal: 8 },
  title: { color: colors.ink, fontSize: 28, fontFamily: font.b, marginBottom: 8 },
  section: { color: colors.ink, fontSize: 18, fontFamily: font.b, marginTop: 18 },
  label: { color: colors.muted, fontFamily: font.sb, marginTop: 10, marginBottom: 4 },
  input: { fontFamily: font.r, minHeight: 48, borderRadius: 12, borderWidth: 1, borderColor: colors.fieldLine, backgroundColor: colors.field, color: colors.ink, paddingHorizontal: 12 , fontSize: 16},
  inputErr: { borderColor: colors.rose },
  pickRow: { flexDirection: "row", alignItems: "center" },
  searchBox: { backgroundColor: colors.glass2, borderRadius: 16, borderColor: colors.line, borderWidth: 1, padding: 8, marginTop: 6, gap: 4 },
  hit: { minHeight: 48, justifyContent: "center", paddingHorizontal: 8, borderRadius: 8 },
  hitText: { color: colors.ink, fontFamily: font.sb },
  hint: { fontFamily: font.r, color: colors.muted, fontSize: 12, marginTop: 2 },
  row: { flexDirection: "row", gap: 8 },
  seg: { flexDirection: "row", backgroundColor: colors.field, borderColor: colors.fieldLine, borderWidth: 1, borderRadius: 14, padding: 4, marginTop: 8 , fontSize: 16},
  segBtn: { flex: 1, minHeight: 44, borderRadius: 10, alignItems: "center", justifyContent: "center" },
  segOn: { backgroundColor: colors.amber },
  segText: { color: colors.muted, fontFamily: font.sb },
  segTextOn: { fontFamily: font.r, color: colors.amberInk },
  card: { backgroundColor: colors.glass2, borderColor: colors.line, borderWidth: 1, borderRadius: 16, padding: 14, marginTop: 18 },
  kicker: { color: colors.amber, letterSpacing: 1.2, fontSize: 12, fontFamily: font.b },
  stats: { flexDirection: "row", flexWrap: "wrap", gap: 6, marginTop: 10 },
  stat: { flex: 1, minWidth: 110, backgroundColor: colors.field, borderRadius: 14, padding: 8 , fontSize: 16},
  statV: { color: colors.ink, fontFamily: font.b, fontSize: 14 },
  statL: { fontFamily: font.r, color: colors.muted, fontSize: 11, marginTop: 2 },
  photoBox: { paddingVertical: 18, backgroundColor: colors.sheet, borderWidth: 1, borderColor: colors.line, borderRadius: 12, marginBottom: 6 },
  photoBar: { flexDirection: "row", justifyContent: "space-between", alignItems: "center", paddingHorizontal: 16, marginTop: 10 },
  retake: { flexDirection: "row", alignItems: "center", gap: 6, height: 34, paddingHorizontal: 12, borderRadius: 17, borderWidth: 1, borderColor: colors.hair, backgroundColor: colors.glass },
  retakeText: { color: colors.acc, fontFamily: font.sb, fontSize: 14 },
  photoBtn: { flexDirection: "row", alignItems: "center", gap: 6, height: 44, paddingHorizontal: 16, borderRadius: 8, borderWidth: 1, borderColor: colors.line2, backgroundColor: colors.glass },
  photoBtnText: { color: colors.ink, fontFamily: font.sb, fontSize: 15 },
  avatarRow: { flexDirection: "row", alignItems: "center", gap: 12, marginTop: 18, padding: 14, borderRadius: 16, borderWidth: 1, borderColor: colors.line, backgroundColor: colors.glass2 },
  avatarTitle: { color: colors.ink, fontFamily: font.b, fontSize: 16 },
  primary: { minHeight: 56, borderRadius: 8, backgroundColor: colors.amber, alignItems: "center", justifyContent: "center", marginTop: 18 },
  primaryText: { color: colors.amberInk, fontFamily: font.b, fontSize: 16 },
  err: { fontFamily: font.r, color: colors.rose, marginTop: 4, fontSize: 12 },
});

export default withV5(RigEditor, { art: "wizard" });
