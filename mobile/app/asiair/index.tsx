import { CalibrationPicker, manualKindsForRig, calibrationEndpoint, type Selection } from "../../src/CalibrationPicker";
// Upload from ASIAIR: a guided wizard. Connect → Location → Area → Pick subs → Flats? → Darks/biases? → Confirm → Join.
// The last step joins the party and starts the upload in the background (src/asiair/rn/controller), then
// opens the party's live view; the upload pill follows the user around the app.
import { useLocalSearchParams, useNavigation, useRouter } from "expo-router";
import { useEffect, useLayoutEffect, useMemo, useState } from "react";
import { ActivityIndicator, Linking, Platform, Pressable, ScrollView, Text, TextInput, View } from "react-native";
import { api } from "../../src/api";
import { asiair, useAsiair } from "../../src/asiair/rn/controller";
import { presentDrives } from "../../src/asiair/sessionPick";
import { isAsiairSsid } from "../../src/asiair/discovery";
import { styles } from "../../src/asiair/rn/styles";
import { COLLECT_IMAGES_LABEL } from "../../src/partyContribute";
import { calibrationPlan, CALIBRATION_PER_KIND, canAdvance, emptyChoices, flatDarkLines, groupsInSources, pickedSubs, pickerSubs, stepTitles, summaryLines, WIZARD_STEPS, WizardChoices } from "../../src/asiair/wizard";
import { useEcosystemLabels } from "../../src/useEcosystem";
import { getEcosystem } from "../../src/ecosystems";
import { BackButton } from "../../src/BackButton";
import { PartyPicker, type PartyChoice } from "../../src/PartyPicker";
import type { RemoteSub } from "../../src/asiair/listing";
import { colors, font } from "../../src/theme";
import { isDesktopHostShell } from "../../src/hosting";
import { WindowsEquipment } from "../../src/asiair/WindowsEquipment";
import { PhoneEquipment } from "../../src/PhoneEquipment";
import { withV5 } from "../../src/v5/withV5";

const mb = (n: number) => (n / 1048576).toFixed(n > 1e9 ? 0 : 1);

function UploadWizard() {
  const router = useRouter();
  const { party, name, host, rig } = useLocalSearchParams<{ party?: string; name?: string; host?: string; rig?: string }>();
  const s = useAsiair();
  const gear = useEcosystemLabels();
  const titles = stepTitles(gear.ecosystemId);
  const [rigId, setRigId] = useState<number | undefined>(rig ? Number(rig) : undefined);
  const [manual, setManual] = useState<Selection[]>([]);
  useEffect(() => {
    if (!rig) api("/api/me/rigs").then(({ rigs }) => setRigId(rigs.find((item: { is_default: boolean }) => item.is_default)?.id)).catch(() => {});
  }, [rig]);
  useEffect(() => {
    if (rigId) api(calibrationEndpoint(rigId)).then((data) => setManual(data.selections)).catch(() => {});
  }, [rigId]);
  const [stepIndex, setStepIndex] = useState(0);
  const [c, setC] = useState<WizardChoices>(emptyChoices);
  const [partyInfo, setPartyInfo] = useState<PartyChoice | null>(party ? { id: String(party), label: name ? String(name) : `Party ${party}` } : null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const step = WIZARD_STEPS[stepIndex];

  useEffect(() => {
    asiair.refreshWifi();
    if (!party) {
      api("/api/parties/current").then((r) => r.party && setPartyInfo((cur) => cur ?? { id: String(r.party.id), label: r.party.target?.name ?? r.party.night_label, name: r.party.target?.name })).catch(() => {});
    }
  }, [party]);

  // Already connected (e.g. came back to start another upload): skip straight past Connect.
  useEffect(() => {
    if (step === "connect" && s.phase === "connected" && s.listedAt) setStepIndex(1);
  }, [s.phase, s.listedAt]);

  const groups = useMemo(() => groupsInSources(s.groups, c.sourceKeys), [s.groups, c.sourceKeys]);
  const picked = groups.filter((g) => c.groupKeys.includes(g.key));
  const offered = useMemo(() => pickerSubs(s.groups, c), [s.groups, c]);
  const chosen = useMemo(() => pickedSubs(s.groups, c), [s.groups, c]);
  // Same function and same lights as startUploadJob, so these counts are exactly what gets uploaded.
  const plan = useMemo(() => calibrationPlan(s.calibration, chosen, { flats: true, darks: true }), [s.calibration, chosen]);
  const manualKinds = manualKindsForRig(manual);
  const counts = { ...plan.counts,
    flatCount: manualKinds.includes("flat") ? 0 : plan.counts.flatCount,
    darkFlatCount: manualKinds.includes("darkflat") ? 0 : plan.counts.darkFlatCount,
    darkCount: manualKinds.includes("dark") ? 0 : plan.counts.darkCount,
    biasCount: manualKinds.includes("bias") ? 0 : plan.counts.biasCount,
  };
  const found = { flat: s.calibration.flat.length, dark: s.calibration.dark.length, bias: s.calibration.bias.length, darkflat: s.calibration.darkflat?.length ?? 0 };
  const ok = canAdvance(step, c, { connected: s.phase === "connected" && !s.listing, sources: s.sources });
  const lightCount = chosen.length;
  const calCount = (c.flats ? counts.flatCount + counts.darkFlatCount : 0) + (c.darks ? counts.darkCount + counts.biasCount : 0);

  // Header Back walks back through the steps like the bottom Back; only step 1 leaves the wizard.
  // Swipe-back would skip out of the wizard, so it is on only at step 1.
  const navigation = useNavigation();
  useLayoutEffect(() => {
    navigation.setOptions({
      gestureEnabled: stepIndex === 0,
      headerLeft: () => (stepIndex === 0
        ? <BackButton fallback={party ? (`/party/${party}` as any) : "/(tabs)/tonight"} />
        : <Pressable accessibilityRole="button" accessibilityLabel="Back" hitSlop={12} testID="header-back" onPress={() => back()} style={{ paddingRight: 12, paddingVertical: 4 }}>
            <Text style={{ fontFamily: font.r, color: colors.ink, fontSize: 17 }}>‹ Back</Text>
          </Pressable>),
    });
  }, [navigation, stepIndex, party]);

  function back() {
    setError("");
    if (stepIndex === 0) return router.canGoBack() ? router.back() : router.replace(party ? (`/party/${party}` as any) : "/(tabs)/tonight");
    setStepIndex((i) => Math.max(0, i - 1));
  }
  function next() {
    setError("");
    if (stepIndex < WIZARD_STEPS.length - 1) setStepIndex(stepIndex + 1);
  }

  async function joinAndUpload() {
    if (!partyInfo) return setError("No party is open right now. Start one from Star Party first.");
    setBusy(true);
    setError("");
    try {
      await asiair.startUploadJob({ partyId: partyInfo.id, partyName: partyInfo.name ?? (name ? String(name) : undefined), rigId, manualKinds,
        sourceKeys: c.sourceKeys, lights: chosen, flats: !!c.flats, darks: !!c.darks });
      // The upload runs on its own; go watch the party. Back from there returns here.
      router.push({ pathname: "/party/[id]", params: { id: partyInfo.id } });
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }

  return (
    <View style={{ flex: 1 }}>
      <ScrollView style={styles.screen} contentContainerStyle={{ paddingBottom: 160 }} keyboardShouldPersistTaps="handled">
        <Dots index={stepIndex} />
        <Text style={styles.kicker}>STEP {stepIndex + 1} OF {WIZARD_STEPS.length}</Text>
        <Text style={styles.title} testID="wizard-title">{titles[step]}</Text>

        {step === "connect" ? <ConnectStep initialHost={host ? String(host) : ""} /> : null}

        {step === "location" ? (
          s.sources.length === 0 ? (
            <Text style={styles.muted}>No light folders on this ASIAIR yet, so there is nothing to choose. Press Next.</Text>
          ) : s.sources.length === 1 ? (
            <View style={styles.card}>
              <Text style={styles.stepTitle}>{s.sources[0].share} · {s.sources[0].root}</Text>
              <Text style={styles.mutedSmall}>{s.sources[0].count} subs · {s.sources[0].targets.join(", ")}</Text>
              <Text style={styles.note}>The only place with subs, so it is used. Press Next.</Text>
            </View>
          ) : (
            <>
              <Text style={styles.muted}>Subs were found in more than one place. Pick which to use.</Text>
              {s.sources.map((src) => {
                const on = c.sourceKeys.includes(src.key);
                return (
                  <Choice key={src.key} on={on} onPress={() => setC({ ...c, groupKeys: [], sourceKeys: on ? c.sourceKeys.filter((k) => k !== src.key) : [...c.sourceKeys, src.key] })}
                    title={`${src.share} · ${src.root}`} body={`${src.count} subs · ${src.targets.join(", ")}`} />
                );
              })}
            </>
          )
        ) : null}

        {step === "flats" ? (
          <>
            {Platform.OS === "web" && <CalibrationPicker rigId={rigId} kinds={["flat", "darkflat"]} lights={chosen}
              initialFilter={chosen[0]?.meta.filter} onChange={setManual} />}
            <Text style={styles.muted}>{manualKinds.includes("flat") ? "Only saved frames matching each filter apply. Missing types are skipped." : found.flat ? `${found.flat} flat frames in the Flat folder; the newest ${counts.flatCount}${counts.flatCount < found.flat ? ` (of ${found.flat})` : ""} matching your subs' filter go up after your lights.` : "No flat frames found on this ASIAIR."} Flats even out vignetting and dust in the shared master.</Text>
            {flatDarkLines(counts.darkFlatCount) ? (
              <View style={styles.fdBlock} testID="wizard-flat-darks">
                <Text style={styles.fdMain} numberOfLines={1}>{flatDarkLines(counts.darkFlatCount)!.main}</Text>
                <Text style={styles.mutedSmall}>{flatDarkLines(counts.darkFlatCount)!.secondary}</Text>
              </View>
            ) : null}
            <YesNo value={c.flats} onChange={(v) => setC({ ...c, flats: v })} />
          </>
        ) : null}

        {step === "darks" ? (
          <>
            {Platform.OS === "web" && <CalibrationPicker rigId={rigId} kinds={["dark", "bias"]} lights={chosen}
              initialFilter={chosen[0]?.meta.filter} onChange={setManual} />}
            {manual.length ? <Text style={styles.muted}>Only saved frames matching each filter apply. Missing types are skipped.</Text> : <Text style={styles.muted}>{found.dark} darks and {found.bias} biases in the Dark and Bias folders. {counts.darkCount} darks{counts.darkCount < found.dark ? ` (of ${found.dark})` : ""} and {counts.biasCount} biases{counts.biasCount < found.bias ? ` (of ${found.bias})` : ""} go up (at most {CALIBRATION_PER_KIND} of each, darks matching your subs' exposure, newest first), after your lights, in the background, so Live view starts right away. They remove hot pixels and sensor glow.</Text>}
            <YesNo value={c.darks} onChange={(v) => setC({ ...c, darks: v })} />
          </>
        ) : null}

        {step === "confirm" ? (
          <View style={styles.card} testID="wizard-summary">
            {summaryLines(c, { sources: s.sources, ...counts, pickedCount: chosen.length, offeredCount: offered.length }).map((l) => <Text key={l} style={styles.stepTitle}>{l}</Text>)}
            {!!manual.length && <Text style={styles.mutedSmall}>Saved manual selections are applied for their matching rig and filters.</Text>}
            <Text style={styles.mutedSmall}>Light transfers begin when you join the party.</Text>
          </View>
        ) : null}

        {step === "area" ? (
          groups.length === 0 ? (
            <Text style={styles.muted}>No light subs here yet. Start a sequence on the ASIAIR, then come back.</Text>
          ) : (
            <>
              <Text style={styles.muted}>Pick the target (field) whose subs go to the party.</Text>
              {groups.map((g) => {
                const on = c.groupKeys.includes(g.key);
                return (
                  <Choice key={g.key} on={on} onPress={() => setC({ ...c, groupKeys: on ? c.groupKeys.filter((k) => k !== g.key) : [...c.groupKeys, g.key] })}
                    title={g.target} body={`Night of ${g.night} · ${g.count} subs · ${mb(g.bytes)} MB · ${(g.exposureSec / 60).toFixed(0)} min${g.filters.length ? ` · ${g.filters.join("/")}` : ""}`} />
                );
              })}
            </>
          )
        ) : null}

        {step === "subs" ? <SubPicker subs={offered} chosen={chosen} onChange={(keys) => setC({ ...c, subKeys: keys })} /> : null}

        {step === "join" ? (
          <View style={styles.card}>
            <Text style={styles.stepTitle}>{partyInfo ? partyInfo.label : "Looking for tonight's party…"}</Text>
            <PartyPicker selected={partyInfo?.id} onSelect={setPartyInfo} />
            <Text style={styles.mutedSmall}>{lightCount} picked light subs ({picked.map((g) => g.target).join(", ")}) {calCount ? `+ ${calCount} calibration frames` : ""}</Text>
            <Text style={styles.mutedSmall}>Joining adds you to the party and its chat, uploads these, then watches the ASIAIR and sends each new sub it saves. Keep the app open: iPhone pauses the watch in the background and catches up when you come back.</Text>
            <Pressable style={styles.button} onPress={joinAndUpload} disabled={busy || !partyInfo} testID="join-upload">
              {busy ? <ActivityIndicator color={colors.amberInk} /> : <Text style={styles.buttonText}>Join party and upload</Text>}
            </Pressable>
          </View>
        ) : null}

        {error ? <Text style={styles.error}>{error}</Text> : null}
      </ScrollView>
      <View style={nav.bar}>
        <Pressable style={[styles.ghost, nav.btn]} onPress={back} testID="wizard-back"><Text style={styles.ghostText}>Back</Text></Pressable>
        {step !== "join" ? (
          <Pressable style={[styles.button, nav.btn, !ok && { opacity: 0.4 }]} disabled={!ok} onPress={next} testID="wizard-next">
            <Text style={styles.buttonText}>Next</Text>
          </Pressable>
        ) : null}
      </View>
    </View>
  );
}

function ConnectStep({ initialHost }: { initialHost: string }) {
  const gear = useEcosystemLabels();
  const eco = gear.ecosystemId ? getEcosystem(gear.ecosystemId) : null;
  if (eco && eco.adapter === "folder") return <FolderConnectStep name={eco.short} prompt={eco.setup_prompt} />;
  return <AsiairConnectStep initialHost={initialHost} />;
}

/** Folder-watch ecosystems (N.I.N.A., APT, ...): no Wi-Fi join, just point at the capture folder. */
function FolderConnectStep({ name, prompt }: { name: string; prompt: string }) {
  const s = useAsiair();
  const [note, setNote] = useState("");
  async function find() {
    setNote("");
    await asiair.discover();
  }
  return (
    <View testID="folder-connect-step">
      <Text style={styles.muted}>{prompt || `Point Star Party at the ${name} capture folder. New lights are read as they are saved.`}</Text>
      <Text style={styles.mutedSmall}>1. In {name}, save lights (FITS or XISF) to your capture folder.</Text>
      <Text style={styles.mutedSmall}>2. Share that folder on this PC or pick it from a drive, then look for it below.</Text>
      <Text style={styles.mutedSmall}>3. Star Party watches the folder and uploads each new sub. It never changes or deletes your files.</Text>
      <Pressable style={styles.button} onPress={find} disabled={s.phase === "discovering"} testID="find-folder">
        {s.phase === "discovering" ? <ActivityIndicator color={colors.amberInk} /> : <Text style={styles.buttonText}>Find my {name} folder</Text>}
      </Pressable>
      {presentDrives(s.shares).length ? (
        <View style={styles.card}>
          <Text style={styles.label}>Drive</Text>
          {presentDrives(s.shares).map((drive) => (
            <Pressable key={drive.id} onPress={() => asiair.chooseDrive(drive.share)} style={styles.ghost} testID={`drive-${drive.id}`}>
              <Text style={styles.ghostText}>{drive.share === s.drive ? "✓ " : ""}{drive.label}</Text>
            </Pressable>
          ))}
          {s.folder ? <Text style={styles.mutedSmall}>Folder: {s.folder}</Text> : null}
        </View>
      ) : null}
      {s.error ? <Text style={styles.error}>{s.error}</Text> : null}
      {note ? <Text style={styles.note}>{note}</Text> : null}
    </View>
  );
}

function AsiairConnectStep({ initialHost }: { initialHost: string }) {
  const s = useAsiair();
  const [manual, setManual] = useState(initialHost);
  const [ssid, setSsid] = useState("");
  const [password, setPassword] = useState("");
  const [note, setNote] = useState("");
  const onAsiairWifi = isAsiairSsid(s.wifi?.ssid);

  async function join() {
    setNote("");
    try {
      const { joinAsiairWifi } = await import("../../src/asiair/rn/network");
      await joinAsiairWifi(ssid.trim() || null, password || null);
      await asiair.refreshWifi();
      setNote("Joined. If the phone says “No internet”, stay connected.");
    } catch (e) {
      setNote(`Could not join from the app (${(e as Error).message}). Use Wi-Fi settings instead.`);
    }
  }
  async function find() {
    setNote("");
    await asiair.discover(manual.trim() || undefined);
  }

  if (s.phase === "connected") {
    return (
      <View style={styles.card}>
        <Text style={styles.okLine}>✓ Connected to {s.host} (found by {s.via})</Text>
        <Text style={styles.mutedSmall}>Storage: {s.shares.join(", ")}</Text>
        <Text style={styles.mutedSmall}>{s.listing ? "Looking for subs…" : `${s.groups.reduce((n, g) => n + g.count, 0)} light subs · ${s.calibration.flat.length} flats · ${s.calibration.darkflat?.length ?? 0} flat darks · ${s.calibration.dark.length} darks · ${s.calibration.bias.length} biases`}</Text>
        <Pressable style={styles.ghost} onPress={() => asiair.disconnect()}><Text style={styles.ghostText}>Choose another ASIAIR</Text></Pressable>
      </View>
    );
  }
  return (
    <>
      <Text style={styles.muted}>Subs copy straight off the ASIAIR over its own Wi-Fi. Star Party only reads; it never changes or deletes anything on the ASIAIR.</Text>
      <Text style={styles.mutedSmall}>{s.wifi?.ssid ? `Now on: ${s.wifi.ssid}${onAsiairWifi ? " ✓" : ""}` : "Join the Wi-Fi that starts with “ASIAIR_”."}</Text>
      <Text style={styles.label}>Wi-Fi name (optional; blank = any ASIAIR_ network on iPhone)</Text>
      <TextInput style={styles.input} autoCapitalize="none" placeholder="ASIAIR_7F2A" placeholderTextColor={colors.muted} value={ssid} onChangeText={setSsid} />
      <Text style={styles.label}>Wi-Fi password (blank if none)</Text>
      <TextInput style={styles.input} autoCapitalize="none" secureTextEntry value={password} onChangeText={setPassword} />
      <Pressable style={styles.ghost} onPress={join}><Text style={styles.ghostText}>Join ASIAIR Wi-Fi</Text></Pressable>
      <Pressable style={styles.ghost} onPress={() => (Platform.OS === "ios" ? Linking.openURL("App-Prefs:WIFI").catch(() => Linking.openSettings()) : Linking.sendIntent("android.settings.WIFI_SETTINGS").catch(() => Linking.openSettings()))}>
        <Text style={styles.ghostText}>Open Wi-Fi settings</Text>
      </Pressable>
      <Text style={styles.label}>ASIAIR address (only if it is not found)</Text>
      <TextInput style={styles.input} autoCapitalize="none" keyboardType="numbers-and-punctuation" placeholder="192.0.2.10 or 198.51.100.20" placeholderTextColor={colors.muted} value={manual} onChangeText={setManual} testID="asiair-address" />
      <Pressable style={styles.button} onPress={find} disabled={s.phase === "discovering"} testID="find-asiair">
        {s.phase === "discovering" ? <ActivityIndicator color={colors.amberInk} /> : <Text style={styles.buttonText}>Find my ASIAIR</Text>}
      </Pressable>
      {presentDrives(s.shares).length ? (
        <View style={styles.card}>
          <Text style={styles.label}>Drive</Text>
          {presentDrives(s.shares).map((drive) => (
            <Pressable key={drive.id} onPress={() => asiair.chooseDrive(drive.share)} style={styles.ghost} testID={`drive-${drive.id}`}>
              <Text style={styles.ghostText}>{drive.share === s.drive ? "✓ " : ""}{drive.label}</Text>
            </Pressable>
          ))}
          {s.folder ? <Text style={styles.mutedSmall}>Folder: {s.folder}</Text> : null}
          {s.folderChoice?.length ? (
            <>
              <Text style={styles.label}>Which folder is {s.targetName || "tonight's target"}?</Text>
              {s.folderChoice.map((name) => (
                <Pressable key={name} onPress={() => asiair.chooseFolder(name)} style={styles.ghost} testID={`folder-${name}`}>
                  <Text style={styles.ghostText}>{name}</Text>
                </Pressable>
              ))}
            </>
          ) : null}
          {s.timeNotice ? <Text style={styles.muted} testID="party-start-unknown">{s.timeNotice}</Text> : <Text style={styles.mutedSmall}>Only frames saved after the party started are uploaded.</Text>}
        </View>
      ) : null}
      {s.error ? <Text style={styles.error}>{s.error}</Text> : null}
      {note ? <Text style={styles.note}>{note}</Text> : null}
      {s.steps.length ? (
        <View style={styles.card}>
          {s.steps.map((st, i) => <Text key={i} style={st.ok ? styles.okLine : styles.mutedSmall}>{st.ok ? "✓" : "·"} {st.method} {st.host}: {st.detail}</Text>)}
        </View>
      ) : null}
    </>
  );
}

const subKeyOf = (x: RemoteSub) => `${x.share}/${x.path}`;
const when = (x: RemoteSub) => new Date(x.capturedAt || x.mtime).toLocaleString([], { month: "short", day: "numeric", hour: "numeric", minute: "2-digit" });

/** Multi-select of the existing light subs. No thumbnails: that would mean reading every 50 MB FITS over Wi-Fi. */
function SubPicker({ subs, chosen, onChange }: { subs: RemoteSub[]; chosen: RemoteSub[]; onChange: (keys: string[]) => void }) {
  const on = new Set(chosen.map(subKeyOf));
  if (!subs.length) return <Text style={styles.muted}>No subs in this area yet. Press Next: new subs are picked up live after you join.</Text>;
  return (
    <>
      <Text style={styles.muted} testID="picker-count">{on.size} of {subs.length} picked. Only these go up now; new subs saved after you join are added automatically.</Text>
      <View style={{ flexDirection: "row", gap: 12 }}>
        <Pressable style={[styles.ghost, { flex: 1 }]} onPress={() => onChange(subs.map(subKeyOf))} testID="pick-all"><Text style={styles.ghostText}>Select all</Text></Pressable>
        <Pressable style={[styles.ghost, { flex: 1 }]} onPress={() => onChange([])} testID="pick-none"><Text style={styles.ghostText}>Select none</Text></Pressable>
      </View>
      {subs.map((x) => {
        const k = subKeyOf(x);
        const sel = on.has(k);
        return (
          <Pressable key={k} accessibilityRole="checkbox" accessibilityState={{ checked: sel }} testID={`pick-${x.name}`}
            onPress={() => onChange(sel ? [...on].filter((y) => y !== k) : [...on, k])}
            style={[styles.card, { flexDirection: "row", alignItems: "center", gap: 12 }, sel && { borderColor: colors.amber }]}>
            <View style={{ width: 44, height: 44, borderRadius: 8, backgroundColor: colors.surf3, alignItems: "center", justifyContent: "center" }}>
              <Text style={{ fontFamily: font.r, color: colors.muted, fontSize: 20 }}>✦</Text>
            </View>
            <View style={{ flex: 1 }}>
              <Text style={styles.stepTitle} numberOfLines={1}>{x.target} · {when(x)}</Text>
              <Text style={styles.mutedSmall}>{x.meta.exptime != null ? `${x.meta.exptime}s` : "? s"}{x.meta.filter ? ` · ${x.meta.filter}` : " · no filter"}{x.meta.gain != null ? ` · gain ${x.meta.gain}` : ""} · {x.name}</Text>
            </View>
            <Text style={{ fontFamily: font.r, color: sel ? colors.amber : colors.muted, fontSize: 20 }}>{sel ? "☑" : "☐"}</Text>
          </Pressable>
        );
      })}
    </>
  );
}

function Dots({ index }: { index: number }) {
  return (
    <View style={{ flexDirection: "row", gap: 8, marginTop: 4 }} accessibilityLabel={`Step ${index + 1} of ${WIZARD_STEPS.length}`}>
      {WIZARD_STEPS.map((st, i) => (
        <View key={st} style={{ width: i === index ? 22 : 8, height: 8, borderRadius: 4, backgroundColor: i <= index ? colors.amber : "#22313f" }} />
      ))}
    </View>
  );
}

function YesNo({ value, onChange }: { value: boolean | null; onChange: (v: boolean) => void }) {
  return (
    <View style={{ flexDirection: "row", gap: 12, marginTop: 8 }}>
      {[true, false].map((v) => (
        <Pressable key={String(v)} onPress={() => onChange(v)} accessibilityRole="radio" accessibilityState={{ checked: value === v }}
          style={[styles.ghost, { flex: 1, marginTop: 0 }, value === v && { backgroundColor: colors.amber, borderColor: colors.amber }]}>
          <Text style={[styles.ghostText, value === v && { color: colors.amberInk, fontFamily: font.b }]}>{v ? "Yes" : "No"}</Text>
        </Pressable>
      ))}
    </View>
  );
}

function Choice({ on, onPress, title, body }: { on: boolean; onPress: () => void; title: string; body: string }) {
  return (
    <Pressable onPress={onPress} accessibilityRole="checkbox" accessibilityState={{ checked: on }} style={[styles.card, on && { borderColor: colors.amber }]}>
      <View style={{ flexDirection: "row", justifyContent: "space-between" }}>
        <Text style={styles.stepTitle}>{title}</Text>
        <Text style={{ fontFamily: font.r, color: on ? colors.amber : colors.muted }}>{on ? "Selected" : "Tap to select"}</Text>
      </View>
      <Text style={styles.mutedSmall}>{body}</Text>
    </Pressable>
  );
}

const nav = {
  bar: { flexDirection: "row" as const, gap: 12, padding: 16, paddingBottom: 28, borderTopWidth: 1, borderTopColor: colors.line, backgroundColor: colors.bg },
  btn: { flex: 1, marginTop: 0 },
};

function AsiairIndex() {
  const { party } = useLocalSearchParams<{ party?: string }>();
  const navigation = useNavigation();
  const desktopEquipment = isDesktopHostShell() && !party;
  const phoneEquipment = !isDesktopHostShell() && !party;
  useLayoutEffect(() => {
    navigation.setOptions({ title: desktopEquipment || phoneEquipment ? "My Equipment" : COLLECT_IMAGES_LABEL, headerShown: phoneEquipment ? false : !isDesktopHostShell() });
  }, [navigation, desktopEquipment, phoneEquipment]);
  // Party uploads keep the wizard. My Equipment is the wave-2 health and calibration screen.
  if (desktopEquipment) return <WindowsEquipment />;
  if (phoneEquipment) return <PhoneEquipment />;
  return <UploadWizard />;
}

export default withV5(AsiairIndex, { art: "app" });
