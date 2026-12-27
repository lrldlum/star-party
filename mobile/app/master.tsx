// Master screen with per-filter tabs: Color, L, R, G, B, Ha, OIII, SII, RGB (mono R+G+B combined into the
// color master) and Blend (Ha / OIII / SII into R, G, B or Lum, plus Auto).
// Data: the party's engine stack (/api/stacks?party_id=...) when there is one, else the target's
// per-filter masters from /api/parties/{id} (view only; blending needs the engine stack).
import { router, useLocalSearchParams } from "expo-router";
import { useCallback, useEffect, useRef, useState } from "react";
import { File, Paths } from "expo-file-system";
import * as Sharing from "expo-sharing";
import { Dimensions, Image, Linking, Pressable, ScrollView, Text, View } from "react-native";
import { api, getServer, getToken } from "../src/api";
import {
  type AutoResult, BAND_COLOR, BLEND_MODES, BLEND_TARGETS, COMBINE_MODES, COMBINE_SAVE_LABEL, type BlendSettings,
  type CombineSettings, type MasterRow, NATURAL_TARGET, type PaletteName, type PaletteSettings, TAB_ACCENT, TARGET_LABEL,
  type TabKey, autoBeforeKind, autoChips, autoComparedText, autoMockLine, bandText, blendBody, blendSaveLabel, blendSources,
  blendTargetText, buildTabs, chipText, clampStrength, combineBody, defaultBlend, defaultCombine, defaultTab,
  formatIntegration, masterFileName, paletteBody, scoreBand, tweakFromAuto,
} from "../src/masters";
import { colors, font } from "../src/theme";
import { DownloadSheet, type SheetTarget } from "../src/DownloadSheet";
import { type DownloadItem, downloadButton, downloadItemFor, type RawSummary } from "../src/downloads";
import { withV5 } from "../src/v5/withV5";
import { themedSheet } from "../src/themedStyles";

type Source = { kind: "stack"; id: string } | { kind: "target"; id: number } | null;
type ExportKey = TabKey | "auto" | "palette";

function MasterScreen() {
  const { party } = useLocalSearchParams<{ party: string }>();
  const [server, setServerUrl] = useState("");
  const [token, setTokenValue] = useState<string | null>(null);
  const [source, setSource] = useState<Source>(null);
  const [rows, setRows] = useState<MasterRow[]>([]);
  const [primary, setPrimary] = useState<string | null>(null);
  const [name, setName] = useState("Master");
  const [tab, setTab] = useState<TabKey | null>(null);
  const [blend, setBlend] = useState<BlendSettings>(defaultBlend("R"));
  const [combine, setCombine] = useState<CombineSettings>(defaultCombine());
  const [blendMode, setBlendMode] = useState<"manual" | "auto">("manual");
  const [auto, setAuto] = useState<AutoResult | null>(null);
  const [pick, setPick] = useState(1); // chip index; the recommended variant sits in the middle
  const [palette, setPalette] = useState<PaletteSettings | null>(null); // set: Manual shows the palette editor
  const [version, setVersion] = useState(0);
  const [masterKind, setMasterKind] = useState<"standard" | "dark-sky">("standard");
  const [busy, setBusy] = useState(false);
  const [split, setSplit] = useState(32); // After covers the core
  const [error, setError] = useState("");
  const [busyFile, setBusyFile] = useState(false);
  const [downloads, setDownloads] = useState<DownloadItem[]>([]);
  const [raw, setRaw] = useState<RawSummary | null>(null);
  const [targetName, setTargetName] = useState("");
  const [sheet, setSheet] = useState<SheetTarget | null>(null);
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
        // Every party member can download every master, composite and saved product.
        const dl = await api(`/api/parties/${encodeURIComponent(String(party))}/masters/downloads`).catch(() => null);
        setDownloads(dl?.items || []);
        // Raw light retention (kept until 1 day after the party ends; partial when the disk guard skipped some).
        api(`/api/stacks/${stack.id}`).then((st) => setRaw(st?.raw ?? null)).catch(() => setRaw(null));
        setTargetName(dl?.target || stack.name);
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
  const sources = blendSources(tabs);
  const auth = token ? { Authorization: `Bearer ${token}` } : undefined;
  const width = Dimensions.get("window").width - 32;
  const has = (ch: string) => rows.some((r) => r.channel === ch && r.subs);
  const stackId = source?.kind === "stack" ? source.id : null;
  // No broadband base (only mono Ha / OIII): Manual is the palette editor.
  const paletteOnly = !["color", "L", "R", "G", "B"].some((c) => has(c)) && has("Ha") && has("OIII");

  function channelUri(ch: string) {
    if (!source) return null;
    if (source.kind === "stack") return `${server}/api/stacks/${source.id}/masters/${ch}/preview`;
    return `${server}/api/targets/${source.id}/masters/${ch}/preview.png`;
  }

  // Ask the engine for a render; debounced so dragging a control does not flood it.
  function schedule(run: () => Promise<unknown>) {
    if (timer.current) clearTimeout(timer.current);
    if (!stackId) return;
    timer.current = setTimeout(async () => {
      setBusy(true);
      try {
        await run();
        setVersion((v) => v + 1);
        setError("");
      } catch (err) {
        setError(err instanceof Error ? err.message : "Could not render.");
      } finally {
        setBusy(false);
      }
    }, 350);
  }
  const postBlend = (b: BlendSettings) => api(`/api/stacks/${stackId}/blend`, { method: "POST", body: JSON.stringify(blendBody(b)) });
  const postCombine = (c: CombineSettings) => api(`/api/stacks/${stackId}/combine`, { method: "POST", body: JSON.stringify(combineBody(c)) });
  function requestBlend(next: BlendSettings) { setBlend(next); schedule(() => postBlend(next)); }
  function requestCombine(next: CombineSettings) { setCombine(next); schedule(() => postCombine(next)); }
  const postPalette = (p: PaletteSettings) => api(`/api/stacks/${stackId}/palette`, { method: "POST", body: JSON.stringify(paletteBody(p)) });
  function requestPalette(next: PaletteSettings) { setPalette(next); schedule(() => postPalette(next)); }
  function runAuto() {
    schedule(async () => {
      const r: AutoResult = await api(`/api/stacks/${stackId}/auto`, { method: "POST", body: "{}" });
      setAuto(r);
      setPick(autoChips(r).pick);
    });
  }
  // A chip next to the recommended one: ask the engine to save that variant instead.
  function pickChip(i: number) {
    if (!auto) return;
    const { chips } = autoChips(auto);
    const index = auto.candidates.indexOf(chips[i]);
    setPick(i);
    schedule(() => api(`/api/stacks/${stackId}/auto`, { method: "POST", body: JSON.stringify({ pick: index }) }));
  }
  // Tweak: Manual with the recipe preloaded (channel blend, or the palette editor for HOO / Foraxx).
  function tweak() {
    if (!auto) return;
    const c = autoChips(auto).chips[pick] ?? auto.candidates[auto.best ?? 0];
    const t = tweakFromAuto(c);
    setBlendMode("manual");
    if (t.kind === "palette") requestPalette(t.palette);
    else { setPalette(null); requestBlend(t.blend); }
  }

  useEffect(() => {
    if (current.empty || version !== 0) return;
    if (active === "blend") { if (paletteOnly) requestPalette(palette ?? { palette: "HOO", haInGreen: 20 }); else requestBlend(blend); }
    if (active === "rgb") requestCombine(combine);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [active, current.empty, source?.kind]);

  function fitsUrl(key: ExportKey) {
    if (!source) return null;
    const st = source.kind === "stack" ? `${server}/api/stacks/${source.id}` : null;
    if (key === "blend") return st && `${st}/blend/${blend.source}_${blend.target}/fits`;
    if (key === "rgb") return st && `${st}/combine/${has("color") ? "color" : "rgb"}/fits`;
    if (key === "auto") return st && `${st}/auto/fits`;
    if (key === "palette") return st && `${st}/palette/${palette?.palette ?? "HOO"}/fits`;
    if (st) return `${st}/masters/${key}/fits`;
    return `${server}/api/targets/${source.id}/masters/${key}/master.fits`;
  }

  // Download the FITS (master, blend, combine or Auto result) to the cache, then save or share it.
  async function exportFits(key: ExportKey, share: boolean) {
    const url = fitsUrl(key);
    if (!url) {
      setError("Blending runs on the party stack; this target has none yet.");
      return;
    }
    setBusyFile(true);
    try {
      // make sure the saved product matches what is on screen before exporting it
      if (key === "blend") await postBlend(blend);
      if (key === "rgb") await postCombine(combine);
      const dest = new File(Paths.cache, masterFileName(name, key, blend.target, blend.source, key === "palette" ? palette?.palette : auto?.recipe));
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

  const blendBase = blend.target === "L" ? (has("L") ? "L" : "color") : (has("color") ? "color" : blend.target);
  const st = stackId ? `${server}/api/stacks/${stackId}` : null;
  const blendAfter = st && `${st}/blend/${blend.source}_${blend.target}/preview?v=${version}`;
  const combineAfter = st && `${st}/combine/${has("color") ? "color" : "rgb"}/preview?v=${version}`;
  const autoAfter = st && auto ? `${st}/auto/preview?v=${version}` : null;
  // Line blends: the engine's base render with After's display curve; palettes compare against the Ha master
  const beforeKind = auto ? autoBeforeKind(auto.recipe, has("color")) : "color";
  const autoBefore = st && beforeKind === "base" ? `${st}/auto/before?v=${version}` : channelUri(beforeKind === "base" ? "color" : beforeKind);
  const paletteAfter = st && palette ? `${st}/palette/${palette.palette}/preview?v=${version}` : null;

  function Compare({ before, after }: { before: string | null; after: string | null }) {
    return (
      <>
        <View style={styles.frame}>
          {after ? <Image source={{ uri: after, headers: auth }} style={styles.preview} resizeMode="cover" /> : null}
          {before ? (
            <View style={[styles.before, { width: (width * split) / 100 }]}>
              <Image source={{ uri: before, headers: auth }} style={{ width, height: 220 }} resizeMode="cover" />
            </View>
          ) : null}
          <Text style={[styles.badge, { left: 8 }]}>Before</Text>
          <Text style={[styles.badge, { right: 8 }]}>{busy ? "Rendering…" : "After"}</Text>
        </View>
        <View style={styles.row}>
          <Pressable onPress={() => setSplit(Math.max(0, split - 25))}><Text style={styles.link}>◀ Before</Text></Pressable>
          <Pressable onPress={() => setSplit(Math.min(100, split + 25))}><Text style={styles.link}>After ▶</Text></Pressable>
        </View>
      </>
    );
  }

  function Strength({ value, onChange }: { value: number; onChange: (v: number) => void }) {
    return (
      <>
        <Text style={styles.label}>Strength · {value}%</Text>
        <View style={styles.stepper}>
          <Pressable style={styles.stepBtn} onPress={() => onChange(clampStrength(value - 5))} accessibilityLabel="Less"><Text style={styles.stepText}>−</Text></Pressable>
          <View style={styles.track}><View style={[styles.fill, { width: `${value}%` }]} /></View>
          <Pressable style={styles.stepBtn} onPress={() => onChange(clampStrength(value + 5))} accessibilityLabel="More"><Text style={styles.stepText}>+</Text></Pressable>
        </View>
        <View style={styles.row}>
          {[0, 25, 50, 75, 100].map((v) => (
            <Pressable key={v} onPress={() => onChange(v)}><Text style={[styles.link, value === v && { color: colors.amber }]}>{v}%</Text></Pressable>
          ))}
        </View>
      </>
    );
  }

  function Seg<T extends string>({ items, value, onPick }: {
    items: { key: T; label: string; enabled?: boolean; dot?: string }[]; value: T; onPick: (k: T) => void;
  }) {
    return (
      <View style={styles.seg}>
        {items.map((it) => {
          const on = it.key === value;
          const off = it.enabled === false;
          return (
            <Pressable key={it.key} disabled={off} accessibilityState={{ selected: on, disabled: off }}
              style={[styles.segBtn, on && styles.segOn, off && { opacity: 0.4 }]} onPress={() => onPick(it.key)}>
              <View style={{ flexDirection: "row", alignItems: "center", gap: 6 }}>
                {it.dot ? <View style={[styles.dot, { backgroundColor: it.dot }]} /> : null}
                <Text style={[styles.segText, on && styles.segTextOn]}>{it.label}</Text>
              </View>
            </Pressable>
          );
        })}
      </View>
    );
  }

  function renderChannel() {
    if (current.empty) {
      return (
        <View style={styles.empty}>
          <Text style={styles.emptyTitle}>No subs yet for {current.key === "color" ? "Color" : `the ${current.label} filter`}</Text>
          <Text style={styles.muted}>{current.emptyText} Subs are grouped by the FILTER in their FITS header.</Text>
        </View>
      );
    }
    return (
      <>
        {stackId ? (
          <View style={styles.row} testID="master-variant-toggle">
            <Pressable onPress={() => setMasterKind("standard")} testID="master-standard"><Text style={[styles.link, masterKind === "standard" && { color: colors.amber }]}>Standard</Text></Pressable>
            <Pressable onPress={() => setMasterKind("dark-sky")} testID="master-dark-sky"><Text style={[styles.link, masterKind === "dark-sky" && { color: colors.amber }]}>Dark-sky weighted</Text></Pressable>
          </View>
        ) : null}
        <View style={styles.frame}>
          {(masterKind === "dark-sky" && stackId
            ? `${server}/api/stacks/${stackId}/masters/dark-sky/preview?v=${version}`
            : channelUri(active)) ? <Image source={{ uri: (masterKind === "dark-sky" && stackId ? `${server}/api/stacks/${stackId}/masters/dark-sky/preview?v=${version}` : channelUri(active))!, headers: auth }} style={styles.preview} resizeMode="cover" /> : null}
        </View>
        <View style={styles.stats}>
          <Stat label="Subs" value={String(current.subs)} />
          <Stat label="Integration" value={formatIntegration(current.exposureSec)} />
          <Stat label="Rigs" value={String(current.rigs)} />
        </View>
        <Text style={styles.muted}>{current.key === "color" ? "The same master as Live stack: one-shot-color subs, debayered and stacked. Mono filters have their own tabs." : `Mono subs shot through ${current.label}.`} Linear FITS master on the shared grid.</Text>
        {stackId ? (
          <Actions primary={downloadButton(dlItem(active), current.label).text} onPrimary={() => openSheet(active, current.label)}
            onShare={() => exportFits(active, true)} disabled={busyFile || !dlItem(active)?.available} />
        ) : (
          <Actions primary={busyFile ? "Getting FITS…" : `Download ${current.label} FITS`} onPrimary={() => exportFits(active, false)}
            onShare={() => exportFits(active, true)} disabled={busyFile} />
        )}
      </>
    );
  }

  function dlItem(id: string) {
    return downloads.find((d) => d.id === id);
  }
  function openSheet(item: string, label: string) {
    setSheet({ item, label });
  }

  // RGB and SHO composites (linear, unstretched FITS). A missing channel greys the button and says which.
  function Composites() {
    return (
      <View style={[styles.card, { marginTop: 14 }]}>
        <Text style={styles.kicker}>COMPOSITES · LINEAR FITS</Text>
        {(["RGB", "SHO"] as const).map((id) => {
          const b = downloadButton(dlItem(id), id);
          const parts = id === "RGB" ? "R · G · B" : "SII→R · Ha→G · OIII→B";
          return (
            <View key={id} style={styles.dlRow}>
              <View style={{ flex: 1 }}>
                <Text style={[styles.weightLabel, !b.enabled && styles.offText]}>{id} composite</Text>
                <Text style={styles.hint}>{b.enabled ? parts : b.reason}</Text>
              </View>
              <Pressable style={[styles.dlBtn, !b.enabled && { opacity: 0.4 }]} disabled={!b.enabled} onPress={() => openSheet(id, `${id} composite`)}
                accessibilityRole="button" accessibilityLabel={b.enabled ? b.text : `${b.text}: ${b.reason}`}>
                <Text style={styles.shareText}>↓ Download</Text>
              </Pressable>
            </View>
          );
        })}
      </View>
    );
  }

  // Saved products (blends, palettes, Auto) download separately once saved.
  function ProductDownload({ item, label }: { item: string; label: string }) {
    if (!stackId) return null;
    const d = dlItem(item);
    return (
      <Pressable style={[styles.dlLink, !d && { opacity: 0.5 }]} disabled={!d} onPress={() => openSheet(item, label)} accessibilityRole="button">
        <Text style={styles.link}>{d ? `↓ Download ${label} · FITS, TIFF, PNG or Send to ASIAIR` : `↓ Download ${label} (save it first)`}</Text>
      </Pressable>
    );
  }

  function renderRgb() {
    if (current.empty) {
      return (
        <View style={styles.empty}>
          <Text style={styles.emptyTitle}>{current.summary}</Text>
          <Text style={styles.muted}>{current.emptyText} RGB combine builds one color image from the mono R, G and B masters, then adds it to the Color master.</Text>
        </View>
      );
    }
    const w = combine.weights;
    return (
      <>
        <Compare before={has("color") ? channelUri("color") : null} after={combineAfter} />
        <Text style={styles.muted}>Mono R, G and B: background and brightness matched per channel, then added to the Color master.</Text>
        {(["R", "G", "B"] as const).map((ch, i) => (
          <View key={ch} style={styles.weightRow}>
            <View style={[styles.dot, { backgroundColor: TAB_ACCENT[ch] }]} />
            <Text style={styles.weightLabel}>{ch} weight · {w[i].toFixed(2)}</Text>
            <Pressable style={styles.stepBtn} accessibilityLabel={`${ch} weight down`}
              onPress={() => requestCombine({ ...combine, weights: w.map((x, j) => (j === i ? Math.max(0, +(x - 0.05).toFixed(2)) : x)) as CombineSettings["weights"] })}>
              <Text style={styles.stepText}>−</Text></Pressable>
            <Pressable style={styles.stepBtn} accessibilityLabel={`${ch} weight up`}
              onPress={() => requestCombine({ ...combine, weights: w.map((x, j) => (j === i ? Math.min(4, +(x + 0.05).toFixed(2)) : x)) as CombineSettings["weights"] })}>
              <Text style={styles.stepText}>+</Text></Pressable>
          </View>
        ))}
        {has("color") ? (
          <>
            <Strength value={combine.strength} onChange={(v) => requestCombine({ ...combine, strength: v })} />
            <Text style={styles.label}>Mix mode</Text>
            <Seg items={COMBINE_MODES.map((m) => ({ key: m.key as string, label: m.label }))} value={combine.mode}
              onPick={(k) => requestCombine({ ...combine, mode: k })} />
            <Text style={styles.muted}>{COMBINE_MODES.find((m) => m.key === combine.mode)?.hint}. The filter masters are not changed; the result is saved as its own FITS.</Text>
          </>
        ) : <Text style={styles.muted}>No Color master: the RGB composite is saved on its own.</Text>}
        <Actions primary={busyFile ? "Saving…" : has("color") ? COMBINE_SAVE_LABEL : "Save as RGB"} onPrimary={() => exportFits("rgb", false)}
          onShare={() => exportFits("rgb", true)} disabled={busyFile || !stackId} />
        {stackId ? <Composites /> : null}
      </>
    );
  }

  function renderBlend() {
    if (current.empty) {
      return (
        <View style={styles.empty}>
          <Text style={styles.emptyTitle}>Nothing to blend yet</Text>
          <Text style={styles.muted}>{current.emptyText}</Text>
        </View>
      );
    }
    return (
      <>
        <Seg items={[{ key: "manual", label: "Manual" }, { key: "auto", label: "✦ Auto" }]} value={blendMode}
          onPick={(k) => { setBlendMode(k); if (k === "auto" && !auto) runAuto(); }} />
        {blendMode === "auto" ? renderAuto() : (paletteOnly || palette) ? renderPalette() : (
          <>
            <Text style={styles.label}>Add</Text>
            <Seg items={sources.map((s) => ({ key: s.key, label: s.key, enabled: s.enabled, dot: TAB_ACCENT[s.key] }))} value={blend.source}
              onPick={(k) => requestBlend({ ...defaultBlend(NATURAL_TARGET[k], k), strength: blend.strength })} />
            {sources.filter((s) => !s.enabled).map((s) => <Text key={s.key} style={styles.hint}>{s.key}: {s.reason}</Text>)}
            <Text style={styles.label}>Into</Text>
            <Seg items={BLEND_TARGETS.map((t) => ({ key: t, label: TARGET_LABEL[t], dot: t === "L" ? TAB_ACCENT.L : TAB_ACCENT[t] }))} value={blend.target}
              onPick={(t) => requestBlend({ ...defaultBlend(t, blend.source), strength: blend.strength })} />
            <Compare before={channelUri(blendBase)} after={blendAfter} />
            <Strength value={blend.strength} onChange={(v) => requestBlend({ ...blend, strength: v })} />
            <View style={styles.labelRow}>
              <Text style={styles.label}>Blend mode</Text>
              <Text style={styles.hint}>{blendTargetText(blend.target)}</Text>
            </View>
            <Seg items={BLEND_MODES[blend.target].map((m) => ({ key: m.key, label: m.label }))} value={blend.mode}
              onPick={(k) => requestBlend({ ...blend, mode: k })} />
            <Text style={styles.muted}>{BLEND_MODES[blend.target].find((m) => m.key === blend.mode)?.hint}. The filter masters are not changed; the blend is saved as its own FITS.</Text>
            <Actions primary={busyFile ? "Saving…" : blendSaveLabel(blend.target, blend.source)} onPrimary={() => exportFits("blend", false)}
              onShare={() => exportFits("blend", true)} disabled={busyFile || !stackId} />
            <ProductDownload item={downloadItemFor("blend", { blendSource: blend.source, blendTarget: blend.target })} label={blendSaveLabel(blend.target, blend.source).replace(/^Save as /, "")} />
          </>
        )}
        {!stackId ? <Text style={styles.muted}>Blending runs on the party stack. This target has no party stack yet.</Text> : null}
      </>
    );
  }

  // Manual palette editor: narrowband-only parties, or Tweak from an Auto HOO / Foraxx pick.
  function renderPalette() {
    const p = palette ?? { palette: "HOO" as PaletteName, haInGreen: 20 };
    return (
      <>
        <View style={styles.labelRow}>
          <Text style={styles.label}>Palette</Text>
          <Text style={styles.hint}>From mono Ha + OIII</Text>
        </View>
        <Seg items={(["HOO", "Foraxx", "SHO"] as PaletteName[]).map((k) => ({ key: k, label: k, enabled: k !== "SHO" || has("SII") }))}
          value={p.palette} onPick={(k) => requestPalette({ ...p, palette: k })} />
        <Compare before={channelUri("Ha")} after={paletteAfter} />
        {p.palette === "HOO" ? (
          <>
            <Text style={styles.label}>Ha in green · {p.haInGreen}%</Text>
            <View style={styles.row}>
              {[0, 10, 20, 30, 40, 50].map((v) => (
                <Pressable key={v} onPress={() => requestPalette({ ...p, haInGreen: v })}>
                  <Text style={[styles.link, p.haInGreen === v && { color: colors.amber }]}>{v}%</Text></Pressable>
              ))}
            </View>
            <Text style={styles.muted}>R = Ha, B = OIII, G = OIII with some Ha mixed in.</Text>
          </>
        ) : (
          <View accessibilityState={{ disabled: true }} accessibilityLabel="Ha in green: auto, set per pixel by Foraxx">
            <Text style={[styles.label, styles.offText]}>Ha in green · auto</Text>
            <View style={[styles.track, { opacity: 0.35, marginTop: 10 }]} />
            <Text style={styles.muted}>Foraxx sets the mix per pixel from Ha and OIII brightness.</Text>
          </View>
        )}
        <Actions primary={busyFile ? "Saving…" : `Save as ${p.palette}`} onPrimary={() => exportFits("palette", false)}
          onShare={() => exportFits("palette", true)} disabled={busyFile || !stackId} />
        <ProductDownload item={downloadItemFor("palette", { palette: p.palette })} label={p.palette} />
        {!paletteOnly ? <Pressable onPress={() => setPalette(null)}><Text style={styles.link}>‹ Back to channel blend</Text></Pressable> : null}
      </>
    );
  }

  function renderAuto() {
    if (!auto) return <Text style={styles.muted}>{busy ? "Picking a recipe…" : "Auto picks a recipe from your masters."}</Text>;
    const band = auto.band ?? scoreBand(auto.compared ? auto.score : null);
    const { chips } = autoChips(auto);
    const chosen = chips[pick];
    return (
      <>
        <View style={styles.card}>
          <Text style={styles.kicker}>✦ AUTO · {auto.recipe}</Text>
          <Text style={styles.cardTitle}>{auto.label}</Text>
          <Text style={styles.muted} numberOfLines={1} accessibilityHint={auto.reason}>{auto.summary}</Text>
          <View style={[styles.row, { alignItems: "center" }]}>
            <Text style={[styles.bandPill, { color: BAND_COLOR[band], borderColor: BAND_COLOR[band] }]}>{bandText(band)}</Text>
            <Text style={styles.hint}>{autoComparedText(auto)}</Text>
          </View>
          <Text style={[styles.hint, styles.mockLine]}>{autoMockLine(auto.provider)}</Text>
        </View>
        {chips.length ? (
          <View style={styles.cands}>
            {chips.map((c, i) => {
              const b = c.band ?? scoreBand(c.score);
              const on = i === pick;
              const rec = c === auto.candidates[auto.best ?? -1];
              return (
                <Pressable key={i} style={[styles.cand, on && styles.candOn]} onPress={() => pickChip(i)}
                  accessibilityRole="button" accessibilityState={{ selected: on }}>
                  <Text style={styles.candText} numberOfLines={1}>{chipText(c)}</Text>
                  <Text style={[styles.candBand, { color: BAND_COLOR[b] }]}>{rec ? "✦ " : ""}{b}</Text>
                </Pressable>
              );
            })}
          </View>
        ) : null}
        <Compare before={autoBefore} after={autoAfter} />
        <View style={styles.actions}>
          <Pressable style={[styles.primaryBtn, (busyFile || !stackId) && { opacity: 0.5 }]} disabled={busyFile || !stackId}
            onPress={() => exportFits("auto", false)} accessibilityRole="button">
            <Text style={styles.primaryText}>{busyFile ? "Saving…" : `Apply · save as ${chosen?.recipe ?? auto.recipe}`}</Text>
          </Pressable>
          <Pressable style={styles.shareBtn} onPress={tweak} accessibilityRole="button"><Text style={styles.shareText}>Tweak</Text></Pressable>
        </View>
        <ProductDownload item="auto" label={chosen?.recipe ?? auto.recipe} />
        {auto.provider === "astrobin" ? <Text style={styles.hint}>{auto.notice}</Text> : null}
      </>
    );
  }

  return (
    <ScrollView style={styles.screen} contentContainerStyle={{ paddingBottom: 40 }}>
      <Text style={styles.title}>{name}</Text>
      {stackId ? (
        <View style={[styles.row, { marginTop: 0, marginBottom: 8, alignItems: "center" }]}>
          <Pressable style={styles.allBtn} onPress={() => setSheet({ all: true })} accessibilityRole="button"
            disabled={!downloads.some((d) => d.available)}>
            <Text style={styles.shareText}>↓ Download all (zip)</Text>
          </Pressable>
          <Pressable style={styles.allBtn} onPress={() => router.push({ pathname: "/sky", params: { party: String(party) } })} accessibilityRole="button">
            <Text style={styles.shareText}>Sky view</Text>
          </Pressable>
        </View>
      ) : null}
      <ScrollView horizontal showsHorizontalScrollIndicator={false} style={styles.tabs} contentContainerStyle={{ gap: 8 }}
        accessibilityRole="tablist">
        {tabs.map((t) => (
          <Pressable key={t.key} onPress={() => setTab(t.key)} accessibilityRole="tab"
            accessibilityState={{ selected: t.key === active }}
            accessibilityLabel={`${t.label}, ${t.summary}`}
            style={[styles.chip, t.key === active && styles.chipOn, t.empty && t.key !== active && styles.chipEmpty]}>
            {t.key === "rgb" ? (["R", "G", "B"] as const).map((c) => <View key={c} style={[styles.dot, { marginRight: -3, backgroundColor: TAB_ACCENT[c], opacity: t.empty ? 0.35 : 1 }]} />)
              : t.key !== "blend" ? <View style={[styles.dot, { backgroundColor: t.accent, opacity: t.empty ? 0.35 : 1 }]} /> : null}
            <Text style={[styles.chipText, t.key === active && styles.chipTextOn]}>{t.label}</Text>
          </Pressable>
        ))}
      </ScrollView>
      {active === "blend" ? renderBlend() : active === "rgb" ? renderRgb() : renderChannel()}
      {error ? <Text style={styles.error}>{error}</Text> : null}
      <DownloadSheet target={sheet} onClose={() => setSheet(null)} server={server} partyId={String(party)} partyName={`Star Party ${party}`}
        targetName={targetName || name} headers={auth ?? {}} items={downloads} raw={raw} />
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

const styles = themedSheet(() => ({
  screen: { flex: 1, backgroundColor: "transparent", padding: 16 },
  kicker: { color: colors.amber, letterSpacing: 1.2, fontSize: 12, fontFamily: font.b },
  title: { color: colors.ink, fontSize: 28, fontFamily: font.b, marginBottom: 8 },
  tabs: { flexGrow: 0, marginBottom: 12 },
  chip: { minHeight: 48, minWidth: 56, paddingHorizontal: 14, borderRadius: 999, borderWidth: 1, borderColor: colors.line,
    backgroundColor: "transparent" /* only the active tab is filled */, flexDirection: "row", alignItems: "center", justifyContent: "center", gap: 6 },
  chipOn: { backgroundColor: colors.amber, borderColor: colors.amber },
  chipEmpty: { backgroundColor: "transparent", borderStyle: "dashed" },
  chipText: { color: colors.ink, fontFamily: font.sb, fontSize: 15 },
  chipTextOn: { fontFamily: font.r, color: colors.amberInk },
  dot: { width: 8, height: 8, borderRadius: 4 },
  frame: { height: 220, backgroundColor: "#05080d", borderRadius: 14, overflow: "hidden" },
  preview: { width: "100%", height: 220 },
  before: { position: "absolute", left: 0, top: 0, bottom: 0, overflow: "hidden", borderRightWidth: 2, borderRightColor: colors.ink },
  badge: { position: "absolute", top: 8, color: colors.ink, backgroundColor: "rgba(7,16,24,.72)", paddingHorizontal: 8, paddingVertical: 2,
    borderRadius: 999, fontSize: 12, fontFamily: font.b, overflow: "hidden" },
  stats: { flexDirection: "row", gap: 8, marginTop: 12 },
  stat: { flex: 1, backgroundColor: colors.glass2, borderColor: colors.line, borderWidth: 1, borderRadius: 16, padding: 12 },
  statValue: { color: colors.ink, fontSize: 20, fontFamily: font.b },
  statLabel: { fontFamily: font.r, color: colors.muted, fontSize: 12, marginTop: 2 },
  empty: { borderWidth: 1, borderStyle: "dashed", borderColor: colors.line, borderRadius: 14, padding: 20, minHeight: 220, justifyContent: "center" },
  emptyTitle: { color: colors.ink, fontSize: 18, fontFamily: font.b },
  muted: { fontFamily: font.r, color: colors.muted, marginTop: 8, lineHeight: 20 },
  label: { color: colors.muted, fontFamily: font.sb, marginTop: 14 },
  seg: { flexDirection: "row", backgroundColor: colors.field, borderColor: colors.fieldLine, borderWidth: 1, borderRadius: 14, padding: 4, marginVertical: 8 , fontSize: 16},
  segBtn: { flex: 1, flexBasis: 0, minHeight: 48, paddingHorizontal: 6, borderRadius: 10, alignItems: "center", justifyContent: "center" },
  actions: { flexDirection: "row", gap: 10, marginTop: 14 },
  primaryBtn: { flex: 1, minHeight: 56, borderRadius: 28, backgroundColor: colors.amber, alignItems: "center", justifyContent: "center", paddingHorizontal: 12 },
  primaryText: { color: colors.amberInk, fontFamily: font.b, fontSize: 16 },
  shareBtn: { minHeight: 56, borderRadius: 28, borderWidth: 1, borderColor: colors.line, alignItems: "center", justifyContent: "center", paddingHorizontal: 18 },
  shareText: { color: colors.teal, fontFamily: font.sb, fontSize: 16 },
  segOn: { backgroundColor: colors.amber },
  segText: { color: colors.muted, fontFamily: font.sb },
  segTextOn: { fontFamily: font.r, color: colors.amberInk },
  stepper: { flexDirection: "row", alignItems: "center", gap: 10, marginTop: 6 },
  stepBtn: { width: 48, height: 48, borderRadius: 24, backgroundColor: colors.glass2, borderColor: colors.line, borderWidth: 1, alignItems: "center", justifyContent: "center" },
  stepText: { color: colors.ink, fontSize: 22, fontFamily: font.b },
  track: { flex: 1, height: 8, borderRadius: 4, backgroundColor: colors.line, overflow: "hidden" },
  fill: { height: 8, backgroundColor: colors.amber },
  row: { flexDirection: "row", gap: 16, marginTop: 8, flexWrap: "wrap" },
  link: { color: colors.teal, fontFamily: font.sb, paddingVertical: 8 },
  error: { fontFamily: font.r, color: colors.rose, marginTop: 10 },
  hint: { fontFamily: font.r, color: colors.muted, fontSize: 13, marginTop: 4 },
  offText: { fontFamily: font.r, color: colors.muted, opacity: 0.6 },
  labelRow: { flexDirection: "row", justifyContent: "space-between", alignItems: "baseline", gap: 8 },
  bandPill: { borderWidth: 1, borderRadius: 999, paddingHorizontal: 10, paddingVertical: 3, fontFamily: font.b, fontSize: 14, overflow: "hidden" },
  mockLine: { borderTopWidth: 1, borderTopColor: colors.line, paddingTop: 8, marginTop: 10 },
  cands: { flexDirection: "row", gap: 8, marginVertical: 10 },
  cand: { flex: 1, flexBasis: 0, height: 52, borderRadius: 16, borderWidth: 1, borderColor: colors.line, backgroundColor: colors.glass2,
    alignItems: "center", justifyContent: "center" },
  candOn: { borderColor: colors.amber, backgroundColor: "#2a1f12" },
  candText: { color: colors.ink, fontFamily: font.sb, fontSize: 15 },
  candBand: { fontFamily: font.b, fontSize: 13 },
  weightRow: { flexDirection: "row", alignItems: "center", gap: 10, marginTop: 10 },
  weightLabel: { color: colors.ink, flex: 1, fontFamily: font.sb },
  card: { backgroundColor: colors.glass2, borderColor: colors.line, borderWidth: 1, borderRadius: 16, padding: 14, marginBottom: 12 },
  cardTitle: { color: colors.ink, fontSize: 20, fontFamily: font.b, marginTop: 4 },
  dlRow: { flexDirection: "row", alignItems: "center", gap: 10, marginTop: 10 },
  dlBtn: { minHeight: 44, borderRadius: 22, borderWidth: 1, borderColor: colors.line, paddingHorizontal: 14, alignItems: "center", justifyContent: "center" },
  dlLink: { marginTop: 6 },
  allBtn: { minHeight: 44, borderRadius: 22, borderWidth: 1, borderColor: colors.line, paddingHorizontal: 14, alignItems: "center", justifyContent: "center" },
}));

export default withV5(MasterScreen, { art: "app" });
