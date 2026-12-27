// Mandatory setup: pick the imaging ecosystem and save rig specs before using Star Party.
import { Image as ExpoImage } from "expo-image";
import { useLocalSearchParams, useRouter } from "expo-router";
import { useEffect, useMemo, useState } from "react";
import { Pressable, ScrollView, StyleSheet, Text, View } from "react-native";
import { api } from "../src/api";
import { ECOSYSTEMS, getEcosystem, labelsFor, type Ecosystem } from "../src/ecosystems";
import { needsOnboarding } from "../src/onboarding";
import { signOut } from "../src/session";
import { blankRig, rigErrors, type RigSpec } from "../src/rigs";
import { colors, font, type } from "../src/theme";
import { bg } from "../src/v5/art";
import { ErrorRow, Field, GlassCard, PrimaryButton, useScreenPadding } from "../src/v5/ui";
import { safeNext } from "./login";
import { themedSheet } from "../src/themedStyles";
import { useAppearance } from "../src/Appearance";
import { useNightMode } from "../src/NightMode";

const GROUPS: { title: string; ids: string[] }[] = [
  { title: "Network pull (SMB)", ids: ["asiair", "seestar", "stellavita", "stellarmate"] },
  { title: "Capture folder watch", ids: ["nina", "apt", "eagle", "kstars", "indigo", "sharpcap"] },
];

export default function Onboarding() {
  const router = useRouter();
  const { next } = useLocalSearchParams<{ next?: string }>();
  const pad = useScreenPadding();
  const { resolved } = useAppearance();
  const { night } = useNightMode();
  const light = !night && resolved === "light";
  const [ecosystems, setEcosystems] = useState<Ecosystem[]>(ECOSYSTEMS);
  const [picked, setPicked] = useState<string>("");
  const [spec, setSpec] = useState<RigSpec>(blankRig());
  const [hasRig, setHasRig] = useState(false);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    api("/api/ecosystems").then((body) => {
      if (Array.isArray(body?.ecosystems) && body.ecosystems.length) setEcosystems(body.ecosystems);
    }).catch(() => {});
    api("/api/me/onboarding").then((status) => {
      if (status?.ecosystem_id) setPicked(status.ecosystem_id);
      setHasRig(!!status?.has_rig);
      if (!needsOnboarding({ onboarding: status })) {
        router.replace((safeNext(next) ?? "/(tabs)/tonight") as never);
      }
    }).catch(() => {});
    api("/api/me/rigs").then((body) => {
      const rig = (body?.rigs || []).find((row: { is_default?: boolean }) => row.is_default) || (body?.rigs || [])[0];
      if (rig) {
        setHasRig(true);
        setSpec({
          name: rig.name || "",
          camera: rig.camera || blankRig().camera,
          telescope: rig.telescope || blankRig().telescope,
          mount: rig.mount || { model: "" },
          reducer: rig.reducer || { model: "None", factor: 1 },
          binning: rig.binning || 1,
        });
      }
    }).catch(() => {});
  }, [next, router]);

  const chosen = getEcosystem(picked) || ecosystems.find((item) => item.id === picked) || null;
  const labels = labelsFor(picked || null);
  const errs = rigErrors(spec);
  const rigReady = hasRig || Object.keys(errs).length === 0;
  const byId = useMemo(() => new Map(ecosystems.map((item) => [item.id, item])), [ecosystems]);

  async function save() {
    setError("");
    if (!picked) {
      setError("Choose the imaging ecosystem this rig uses.");
      return;
    }
    if (!rigReady) {
      setError(Object.values(errs)[0] || "Fill in the rig specs.");
      return;
    }
    setBusy(true);
    try {
      const body: { ecosystem_id: string; rig?: RigSpec } = { ecosystem_id: picked };
      if (!hasRig) body.rig = spec;
      await api("/api/me/onboarding", { method: "PUT", body: JSON.stringify(body) });
      router.replace((safeNext(next) ?? "/(tabs)/tonight") as never);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not save your rig setup.");
    } finally {
      setBusy(false);
    }
  }

  const num = (v: string) => (v.trim() === "" ? 0 : Number(v.replace(",", ".")));

  return (
    <View style={[styles.screen, light && { backgroundColor: "#FFFFFF" }]} testID="onboarding">
      {light ? null : <ExpoImage source={bg.signin} contentFit="cover" style={StyleSheet.absoluteFill} pointerEvents="none" />}
      <ScrollView style={{ flex: 1 }} contentContainerStyle={[pad, { paddingTop: 20, paddingBottom: 40 }]} keyboardShouldPersistTaps="handled">
        <Text style={[type.h1, { color: colors.ink }]}>Set up your rig</Text>
        <Text style={styles.lede}>Star Party needs your imaging ecosystem and rig specs before the first night.</Text>
        {GROUPS.map((group) => (
          <GlassCard key={group.title} style={styles.card}>
            <Text style={styles.group}>{group.title}</Text>
            {group.ids.map((id) => {
              const item = byId.get(id);
              if (!item) return null;
              const on = picked === id;
              return (
                <Pressable
                  key={id}
                  onPress={() => setPicked(id)}
                  style={[styles.choice, on && styles.choiceOn]}
                  accessibilityRole="button"
                  testID={`ecosystem-${id}`}
                >
                  <Text style={[styles.choiceTitle, on && styles.choiceTitleOn]}>{item.label}</Text>
                  <Text style={styles.choiceMeta}>{item.connect_label}</Text>
                </Pressable>
              );
            })}
          </GlassCard>
        ))}
        {chosen ? <Text style={styles.prompt} testID="ecosystem-prompt">{chosen.setup_prompt}</Text> : null}
        {chosen ? <Text style={styles.muted} testID="ecosystem-connect-label">{labels.connect_short}</Text> : null}
        {chosen?.setup_steps?.length ? (
          <GlassCard style={styles.card} testID="ecosystem-setup-steps">
            <Text style={styles.group}>How to connect and import</Text>
            {chosen.setup_steps.map((step) => (
              <Text key={step} style={styles.muted}>{step}</Text>
            ))}
          </GlassCard>
        ) : null}

        {!hasRig ? (
          <GlassCard style={styles.card}>
            <Text style={styles.group}>Rig specs</Text>
            {chosen?.rig_profiles?.length ? (
              <View style={{ gap: 8 }}>
                <Text style={styles.muted}>Fill the sealed Seestar optics, or type another rig.</Text>
                {chosen.rig_profiles.map((profile) => (
                  <Pressable
                    key={profile.id}
                    onPress={() => setSpec({
                      name: spec.name || profile.name,
                      camera: { ...profile.camera },
                      telescope: { ...profile.telescope },
                      mount: { ...profile.mount },
                      reducer: { ...profile.reducer },
                      binning: profile.binning,
                    })}
                    style={styles.choice}
                    accessibilityRole="button"
                    testID={`rig-profile-${profile.id}`}
                  >
                    <Text style={styles.choiceTitle}>{profile.model}</Text>
                    <Text style={styles.choiceMeta}>
                      {profile.telescope.aperture_mm} mm · {profile.telescope.focal_mm} mm · {profile.camera.pixel_um} µm
                    </Text>
                  </Pressable>
                ))}
              </View>
            ) : null}
            <Field label="Rig name" value={spec.name} onChangeText={(name) => setSpec({ ...spec, name })} placeholder="Backyard rig" testID="onboarding-rig-name" />
            <Field label="Camera" value={spec.camera.model} onChangeText={(model) => setSpec({ ...spec, camera: { ...spec.camera, model } })} placeholder="ZWO ASI2600MC Pro" testID="onboarding-camera" />
            <Field label="Pixel size (µm)" value={spec.camera.pixel_um ? String(spec.camera.pixel_um) : ""} onChangeText={(v) => setSpec({ ...spec, camera: { ...spec.camera, pixel_um: num(v) } })} placeholder="3.76" testID="onboarding-pixel" />
            <Field label="Sensor width (px)" value={spec.camera.width_px ? String(spec.camera.width_px) : ""} onChangeText={(v) => setSpec({ ...spec, camera: { ...spec.camera, width_px: num(v) } })} placeholder="6248" testID="onboarding-width" />
            <Field label="Sensor height (px)" value={spec.camera.height_px ? String(spec.camera.height_px) : ""} onChangeText={(v) => setSpec({ ...spec, camera: { ...spec.camera, height_px: num(v) } })} placeholder="4176" testID="onboarding-height" />
            <Field label="Telescope" value={spec.telescope.model} onChangeText={(model) => setSpec({ ...spec, telescope: { ...spec.telescope, model } })} placeholder="Newtonian" testID="onboarding-scope" />
            <Field label="Aperture (mm)" value={spec.telescope.aperture_mm ? String(spec.telescope.aperture_mm) : ""} onChangeText={(v) => setSpec({ ...spec, telescope: { ...spec.telescope, aperture_mm: num(v) } })} placeholder="150" testID="onboarding-aperture" />
            <Field label="Focal length (mm)" value={spec.telescope.focal_mm ? String(spec.telescope.focal_mm) : ""} onChangeText={(v) => setSpec({ ...spec, telescope: { ...spec.telescope, focal_mm: num(v) } })} placeholder="600" testID="onboarding-focal" />
          </GlassCard>
        ) : (
          <Text style={styles.muted}>Your saved rig stays as it is. You can edit it later on Profile.</Text>
        )}
        {error ? <ErrorRow text={error} testID="onboarding-error" /> : null}
        <PrimaryButton title={busy ? "Saving…" : "Save and continue"} onPress={save} busy={busy} style={{ marginTop: 12 }} testID="onboarding-save" />
        <Text style={styles.muted} testID="onboarding-nav-note">Finish this setup to use the rest of Star Party. The sidebar opens again after you save.</Text>
        <Pressable
          testID="onboarding-sign-out"
          accessibilityRole="button"
          onPress={() => { void signOut().finally(() => router.replace("/login")); }}
          style={{ marginTop: 12, alignSelf: "center", padding: 10 }}
        >
          <Text style={{ color: colors.acc, fontFamily: font.sb, fontSize: 14 }}>Sign Out</Text>
        </Pressable>
      </ScrollView>
    </View>
  );
}

const styles = themedSheet(() => ({
  screen: { flex: 1, backgroundColor: colors.bg },
  lede: { color: colors.ink2, fontSize: 15, fontFamily: font.r, marginTop: 6, marginBottom: 8 },
  card: { marginTop: 14, padding: 16, gap: 8, maxWidth: 560, width: "100%", alignSelf: "center" },
  group: { color: colors.ink, fontFamily: font.sb, fontSize: 16, marginBottom: 4 },
  choice: { borderWidth: 1, borderColor: colors.line, borderRadius: 14, padding: 12, gap: 2 },
  choiceOn: { borderColor: colors.acc, backgroundColor: colors.glass2 },
  choiceTitle: { color: colors.ink, fontFamily: font.sb, fontSize: 15 },
  choiceTitleOn: { color: colors.acc },
  choiceMeta: { color: colors.muted, fontFamily: font.r, fontSize: 13 },
  prompt: { color: colors.ink2, fontFamily: font.r, fontSize: 14, marginTop: 12, maxWidth: 560, alignSelf: "center" },
  muted: { color: colors.muted, fontFamily: font.r, fontSize: 13, marginTop: 8, maxWidth: 560, alignSelf: "center" },
}));
