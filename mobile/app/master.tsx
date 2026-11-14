// Master screen with per-filter tabs: Color, L, R, G, B, Ha, OIII, SII, and Blend (Ha -> R / Ha -> L).
// Data: the party's engine stack (/api/stacks?party_id=...) when there is one, else the target's
// per-filter masters from /api/parties/{id} (view only; blending needs the engine stack).
import { useLocalSearchParams } from "expo-router";
import { useCallback, useEffect, useRef, useState } from "react";
import { File, Paths } from "expo-file-system";
import * as Sharing from "expo-sharing";
import { Dimensions, Image, Pressable, ScrollView, StyleSheet, Text, View } from "react-native";
import { api, getServer, getToken } from "../src/api";
import {
  BLEND_MODES, type BlendSettings, type BlendTarget, type MasterRow, type TabKey, blendBody, blendSaveLabel, buildTabs,
  clampStrength, defaultBlend, defaultTab, formatIntegration, masterFileName,
} from "../src/masters";
import { colors } from "../src/theme";

type Source = { kind: "stack"; id: string } | { kind: "target"; id: number } | null;

export default function MasterScreen() {
  const { party } = useLocalSearchParams<{ party: string }>();
  const [server, setServerUrl] = useState("");
  const [token, setTokenValue] = useState<string | null>(null);
  const [source, setSource] = useState<Source>(null);
  const [rows, setRows] = useState<MasterRow[]>([]);
  const [primary, setPrimary] = useState<string | null>(null);
  const [name, setName] = useState("Master");
  const [tab, setTab] = useState<TabKey | null>(null);
  const [blend, setBlend] = useState<BlendSettings>(defaultBlend("R"));
  const [blendVersion, setBlendVersion] = useState(0);
  const [blendBusy, setBlendBusy] = useState(false);
  const [split, setSplit] = useState(50);
  const [error, setError] = useState("");
  const [busyFile, setBusyFile] = useState(false);
  const timer = useRef<ReturnType<typeof setTimeout> | null>(null);

  const load = useCallback(async () => {
    try {
      setServerUrl(await getServer());
      setTokenValue(await getToken());
      const found = await api(`/api/stacks?party_id=${encodeURIComponent(String(party))}`);
      const stack = (found.stacks || [])[0];
      if (stack) {
        const m = await api(`/api/stacks/${stack.id}/masters`);
        setSource({ kind: "stack", id: stack.id });
        setRows(m.masters || []);
        setPrimary(m.primary || null);
        setName(stack.name);
      } else {
        const data = await api(`/api/parties/${party}`);
        const target = data.party?.stack;
        setSource(target ? { kind: "target", id: target.id } : null);
        setRows(target?.masters || []);
        setPrimary(target?.masters?.find((r: MasterRow) => !r.empty)?.channel ?? null);
        setName(target?.name || "Star Party");
      }
      setError("");
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not load the masters.");
    }
  }, [party]);

  useEffect(() => {
    load();
    const t = setInterval(load, 8000);
    return () => clearInterval(t);
  }, [load]);

  const tabs = buildTabs(rows);
  const active = tab ?? defaultTab(tabs, primary);
  const current = tabs.find((t) => t.key === active)!;
  const auth = token ? { Authorization: `Bearer ${token}` } : undefined;
  const width = Dimensions.get("window").width - 32;

  function channelUri(ch: string) {
    if (!source) return null;
    if (source.kind === "stack") return `${server}/api/stacks/${source.id}/masters/${ch}/preview`;
    return `${server}/api/targets/${source.id}/masters/${ch}/preview.png`;
  }

  // Ask the engine for a blend render; debounced so dragging the strength does not flood it.
  function requestBlend(next: BlendSettings) {
    setBlend(next);
    if (timer.current) clearTimeout(timer.current);
    if (source?.kind !== "stack") return;
    timer.current = setTimeout(async () => {
      setBlendBusy(true);
      try {
        await api(`/api/stacks/${source.id}/blend`, { method: "POST", body: JSON.stringify(blendBody(next)) });
        setBlendVersion((v) => v + 1);
        setError("");
      } catch (err) {
        setError(err instanceof Error ? err.message : "Could not blend.");
      } finally {
        setBlendBusy(false);
      }
    }, 350);
  }

  useEffect(() => {
    if (active === "blend" && !current.empty && blendVersion === 0) requestBlend(blend);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [active, current.empty, source?.kind]);

  function fitsUrl(key: TabKey) {
    if (!source) return null;
    if (key === "blend") return source.kind === "stack" ? `${server}/api/stacks/${source.id}/blend/${blend.target}/fits` : null;
    if (source.kind === "stack") return `${server}/api/stacks/${source.id}/masters/${key}/fits`;
    return `${server}/api/targets/${source.id}/masters/${key}/master.fits`;
  }

  // Download the linear FITS (master or saved blend) to the cache, then save or share it from the share sheet.
  async function exportFits(key: TabKey, share: boolean) {
    const url = fitsUrl(key);
    if (!url) {
      setError("Blending runs on the party stack; this target has none yet.");
      return;
    }
    setBusyFile(true);
    try {
      if (key === "blend") {
        // make sure the saved blend matches what is on screen before exporting it
        await api(`/api/stacks/${(source as { id: string }).id}/blend`, { method: "POST", body: JSON.stringify(blendBody(blend)) });
      }
      const dest = new File(Paths.cache, masterFileName(name, key, blend.target));
      if (dest.exists) dest.delete();
      const file = await File.downloadFileAsync(url, dest, { headers: auth });
      if (await Sharing.isAvailableAsync()) {
        await Sharing.shareAsync(file.uri, { mimeType: "application/fits", dialogTitle: share ? "Share master" : "Save master", UTI: "public.data" });
      }
      setError("");
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not get the FITS.");
    } finally {
      setBusyFile(false);
    }
  }

  const beforeUri = channelUri(blend.target === "R" ? (rows.some((r) => r.channel === "color" && r.subs) ? "color" : "R")
    : (rows.some((r) => r.channel === "L" && r.subs) ? "L" : "color"));
  const afterUri = source?.kind === "stack" ? `${server}/api/stacks/${source.id}/blend/${blend.target}/preview?v=${blendVersion}` : null;

  return (
    <ScrollView style={styles.screen} contentContainerStyle={{ paddingBottom: 40 }}>
      <Text style={styles.kicker}>MASTER</Text>
      <Text style={styles.title}>{name}</Text>
      <ScrollView horizontal showsHorizontalScrollIndicator={false} style={styles.tabs} contentContainerStyle={{ gap: 8 }}
        accessibilityRole="tablist">
        {tabs.map((t) => (
          <Pressable key={t.key} onPress={() => setTab(t.key)} accessibilityRole="tab"
            accessibilityState={{ selected: t.key === active }}
            accessibilityLabel={`${t.label} master, ${t.summary}`}
            style={[styles.chip, t.key === active && styles.chipOn, t.empty && t.key !== active && styles.chipEmpty]}>
            {t.key !== "blend" ? <View style={[styles.dot, { backgroundColor: t.accent, opacity: t.empty ? 0.35 : 1 }]} /> : null}
            <Text style={[styles.chipText, t.key === active && styles.chipTextOn]}>{t.label}</Text>
          </Pressable>
        ))}
      </ScrollView>

      {active !== "blend" ? (
        current.empty ? (
          <View style={styles.empty}>
            <Text style={styles.emptyTitle}>No subs yet for {current.key === "color" ? "Color" : `the ${current.label} filter`}</Text>
            <Text style={styles.muted}>{current.emptyText} Subs are grouped by the FILTER in their FITS header.</Text>
          </View>
        ) : (
          <>
            <View style={styles.frame}>
              {channelUri(active) ? <Image source={{ uri: channelUri(active)!, headers: auth }} style={styles.preview} resizeMode="cover" /> : null}
            </View>
            <View style={styles.stats}>
              <Stat label="Subs" value={String(current.subs)} />
              <Stat label="Integration" value={formatIntegration(current.exposureSec)} />
              <Stat label="Rigs" value={String(current.rigs)} />
            </View>
            <Text style={styles.muted}>{current.key === "color" ? "The same master as Live stack: one-shot-color subs, debayered and stacked. Mono filters have their own tabs." : `Mono subs shot through ${current.label}.`} Linear FITS master on the shared grid.</Text>
            <Actions primary={busyFile ? "Getting FITS…" : `Download ${current.label} FITS`} onPrimary={() => exportFits(active, false)}
              onShare={() => exportFits(active, true)} disabled={busyFile} />
          </>
        )
      ) : current.empty ? (
        <View style={styles.empty}>
          <Text style={styles.emptyTitle}>Nothing to blend yet</Text>
          <Text style={styles.muted}>{current.emptyText}</Text>
        </View>
      ) : (
        <>
          <View style={styles.seg}>
            {(["R", "L"] as BlendTarget[]).map((t) => (
              <Pressable key={t} style={[styles.segBtn, blend.target === t && styles.segOn]}
                onPress={() => requestBlend({ ...defaultBlend(t), strength: blend.strength })}>
                <Text style={[styles.segText, blend.target === t && styles.segTextOn]}>{t === "R" ? "Ha → Red" : "Ha → Lum"}</Text>
              </Pressable>
            ))}
          </View>
          <View style={styles.frame}>
            {afterUri ? <Image source={{ uri: afterUri, headers: auth }} style={styles.preview} resizeMode="cover" /> : null}
            {beforeUri ? (
              <View style={[styles.before, { width: (width * split) / 100 }]}>
                <Image source={{ uri: beforeUri, headers: auth }} style={{ width, height: 220 }} resizeMode="cover" />
              </View>
            ) : null}
            <Text style={[styles.badge, { left: 8 }]}>Before</Text>
            <Text style={[styles.badge, { right: 8 }]}>{blendBusy ? "Rendering…" : "After"}</Text>
          </View>
          <View style={styles.row}>
            <Pressable onPress={() => setSplit(Math.max(0, split - 25))}><Text style={styles.link}>◀ Before</Text></Pressable>
            <Pressable onPress={() => setSplit(Math.min(100, split + 25))}><Text style={styles.link}>After ▶</Text></Pressable>
          </View>
          <Text style={styles.label}>Strength · {blend.strength}%</Text>
          <View style={styles.stepper}>
            <Pressable style={styles.stepBtn} onPress={() => requestBlend({ ...blend, strength: clampStrength(blend.strength - 5) })}><Text style={styles.stepText}>−</Text></Pressable>
            <View style={styles.track}><View style={[styles.fill, { width: `${blend.strength}%` }]} /></View>
            <Pressable style={styles.stepBtn} onPress={() => requestBlend({ ...blend, strength: clampStrength(blend.strength + 5) })}><Text style={styles.stepText}>+</Text></Pressable>
          </View>
          <View style={styles.row}>
            {[0, 25, 50, 75, 100].map((v) => (
              <Pressable key={v} onPress={() => requestBlend({ ...blend, strength: v })}><Text style={[styles.link, blend.strength === v && { color: colors.amber }]}>{v}%</Text></Pressable>
            ))}
          </View>
          <Text style={styles.label}>Blend mode</Text>
          <View style={styles.seg}>
            {BLEND_MODES[blend.target].map((m) => (
              <Pressable key={m.key} style={[styles.segBtn, blend.mode === m.key && styles.segOn]} onPress={() => requestBlend({ ...blend, mode: m.key })}>
                <Text style={[styles.segText, blend.mode === m.key && styles.segTextOn]}>{m.label}</Text>
              </Pressable>
            ))}
          </View>
          <Text style={styles.muted}>{BLEND_MODES[blend.target].find((m) => m.key === blend.mode)?.hint}. The Color, R and L masters are not changed; the blend is saved as its own FITS.</Text>
          <Actions primary={busyFile ? "Saving…" : blendSaveLabel(blend.target)} onPrimary={() => exportFits("blend", false)}
            onShare={() => exportFits("blend", true)} disabled={busyFile || source?.kind !== "stack"} />
          {source?.kind !== "stack" ? <Text style={styles.muted}>Blending runs on the party stack. This target has no party stack yet.</Text> : null}
        </>
      )}
      {error ? <Text style={styles.error}>{error}</Text> : null}
    </ScrollView>
  );
}

function Actions({ primary, onPrimary, onShare, disabled }: { primary: string; onPrimary: () => void; onShare: () => void; disabled?: boolean }) {
  return (
    <View style={styles.actions}>
      <Pressable style={[styles.primaryBtn, disabled && { opacity: 0.5 }]} onPress={onPrimary} disabled={disabled} accessibilityRole="button">
        <Text style={styles.primaryText}>{primary}</Text>
      </Pressable>
      <Pressable style={[styles.shareBtn, disabled && { opacity: 0.5 }]} onPress={onShare} disabled={disabled} accessibilityRole="button">
        <Text style={styles.shareText}>Share</Text>
      </Pressable>
    </View>
  );
}

function Stat({ label, value }: { label: string; value: string }) {
  return (
    <View style={styles.stat}>
      <Text style={styles.statValue}>{value}</Text>
      <Text style={styles.statLabel}>{label}</Text>
    </View>
  );
}

const styles = StyleSheet.create({
  screen: { flex: 1, backgroundColor: colors.bg, padding: 16 },
  kicker: { color: colors.amber, letterSpacing: 1.2, fontSize: 12, fontWeight: "700" },
  title: { color: colors.ink, fontSize: 28, fontWeight: "700", marginBottom: 8 },
  tabs: { flexGrow: 0, marginBottom: 12 },
  chip: { minHeight: 48, minWidth: 56, paddingHorizontal: 14, borderRadius: 999, borderWidth: 1, borderColor: colors.line,
    backgroundColor: colors.card, flexDirection: "row", alignItems: "center", justifyContent: "center", gap: 6 },
  chipOn: { backgroundColor: colors.amber, borderColor: colors.amber },
  chipEmpty: { backgroundColor: "transparent", borderStyle: "dashed" },
  chipText: { color: colors.ink, fontWeight: "600", fontSize: 15 },
  chipTextOn: { color: colors.amberInk },
  dot: { width: 8, height: 8, borderRadius: 4 },
  frame: { height: 220, backgroundColor: "#05080d", borderRadius: 14, overflow: "hidden" },
  preview: { width: "100%", height: 220 },
  before: { position: "absolute", left: 0, top: 0, bottom: 0, overflow: "hidden", borderRightWidth: 2, borderRightColor: colors.ink },
  badge: { position: "absolute", top: 8, color: colors.ink, backgroundColor: "rgba(7,16,24,.72)", paddingHorizontal: 8, paddingVertical: 2,
    borderRadius: 999, fontSize: 12, fontWeight: "700", overflow: "hidden" },
  stats: { flexDirection: "row", gap: 8, marginTop: 12 },
  stat: { flex: 1, backgroundColor: colors.card, borderColor: colors.line, borderWidth: 1, borderRadius: 12, padding: 12 },
  statValue: { color: colors.ink, fontSize: 20, fontWeight: "700" },
  statLabel: { color: colors.muted, fontSize: 12, marginTop: 2 },
  empty: { borderWidth: 1, borderStyle: "dashed", borderColor: colors.line, borderRadius: 14, padding: 20, minHeight: 220, justifyContent: "center" },
  emptyTitle: { color: colors.ink, fontSize: 18, fontWeight: "700" },
  muted: { color: colors.muted, marginTop: 8, lineHeight: 20 },
  label: { color: colors.muted, fontWeight: "600", marginTop: 14 },
  seg: { flexDirection: "row", backgroundColor: "#0b141e", borderColor: colors.line, borderWidth: 1, borderRadius: 14, padding: 4, marginVertical: 8 },
  segBtn: { flex: 1, flexBasis: 0, minHeight: 48, paddingHorizontal: 6, borderRadius: 10, alignItems: "center", justifyContent: "center" },
  actions: { flexDirection: "row", gap: 10, marginTop: 14 },
  primaryBtn: { flex: 1, minHeight: 56, borderRadius: 28, backgroundColor: colors.amber, alignItems: "center", justifyContent: "center", paddingHorizontal: 12 },
  primaryText: { color: colors.amberInk, fontWeight: "700", fontSize: 16 },
  shareBtn: { minHeight: 56, borderRadius: 28, borderWidth: 1, borderColor: colors.line, alignItems: "center", justifyContent: "center", paddingHorizontal: 18 },
  shareText: { color: colors.teal, fontWeight: "600", fontSize: 16 },
  segOn: { backgroundColor: colors.amber },
  segText: { color: colors.muted, fontWeight: "600" },
  segTextOn: { color: colors.amberInk },
  stepper: { flexDirection: "row", alignItems: "center", gap: 10, marginTop: 6 },
  stepBtn: { width: 48, height: 48, borderRadius: 24, backgroundColor: colors.card, borderColor: colors.line, borderWidth: 1, alignItems: "center", justifyContent: "center" },
  stepText: { color: colors.ink, fontSize: 22, fontWeight: "700" },
  track: { flex: 1, height: 8, borderRadius: 4, backgroundColor: colors.line, overflow: "hidden" },
  fill: { height: 8, backgroundColor: colors.amber },
  row: { flexDirection: "row", gap: 16, marginTop: 8, flexWrap: "wrap" },
  link: { color: colors.teal, fontWeight: "600", paddingVertical: 8 },
  error: { color: colors.rose, marginTop: 10 },
});
