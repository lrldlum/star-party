// Masters & Library: finished stacks and master frames from past (and tonight's) sessions.
import { File, Paths } from "expo-file-system";
import * as Sharing from "expo-sharing";
import { useRouter } from "expo-router";
import { useEffect, useState } from "react";
import { Image, Platform, Pressable, ScrollView, StyleSheet, Text, View } from "react-native";
import { getServer, getToken } from "../src/api";
import { getLibrary, type LibraryMaster, type LibraryStack, type TargetMasterRow } from "../src/parties";
import { dedupeRigNames, duration } from "../src/libraryUtils";
import { MASTER_KIND_LABEL, sortMasters } from "../src/calibrationStatus";
import { FINAL_DOWNLOADS, isFinalMasterKind } from "../src/finalMasters";
import { font } from "../src/theme";
import { isDesktopHostShell } from "../src/hosting";
import { StarboardLibrary } from "../src/StarboardLibrary";
import { NightEmergenceExport } from "../src/NightEmergenceExport";
import { phone, phoneType } from "../src/phoneTokens";
import { cardArt, cardArtKey } from "../src/v5/art";
import { themedSheet } from "../src/themedStyles";
import { AppearanceToggle } from "../src/Appearance";
import { TabErrorBoundary } from "../src/TabErrorBoundary";

type Lib = Awaited<ReturnType<typeof getLibrary>>;

function PhoneLibrary() {
  const router = useRouter();
  const [tab, setTab] = useState<"stacks" | "masters">("stacks");
  const [lib, setLib] = useState<Lib | null>(null);
  const [server, setServer] = useState("");
  const [token, setToken] = useState<string | null>(null);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState<string | null>(null);

  useEffect(() => {
    (async () => {
      setServer(await getServer());
      setToken(await getToken());
      try { setLib(await getLibrary()); } catch (e) { setError(e instanceof Error ? e.message : "Could not load the library."); setLib({ stacks: [], masters: [], target_masters: [] }); }
    })();
  }, []);

  const auth = token ? { Authorization: `Bearer ${token}` } : undefined;
  const thumb = (u: string | null | undefined) => (u ? { uri: server + u, headers: auth } : null);

  async function shareFile(key: string, url: string, filename: string, mime: string) {
    setBusy(key);
    setError("");
    try {
      if (Platform.OS === "web") { (globalThis as any).open?.(server + url, "_blank"); return; }
      const dest = new File(Paths.cache, filename);
      if (dest.exists) dest.delete();
      const file = await File.downloadFileAsync(server + url, dest, { headers: auth });
      if (await Sharing.isAvailableAsync()) await Sharing.shareAsync(file.uri, { mimeType: mime, dialogTitle: "Share" });
    } catch (e) {
      setError(e instanceof Error ? e.message : "Could not get the file.");
    } finally {
      setBusy(null);
    }
  }

  const empty = lib && (tab === "stacks" ? !lib.stacks.length : !lib.masters.length && !lib.target_masters.length);
  return (
    <View style={st.screen} testID="phone-library">
    <ScrollView style={{ flex: 1, minHeight: 0 }} contentContainerStyle={{ padding: 20, paddingBottom: 28 }}>
      <View style={{ flexDirection: "row", alignItems: "center", justifyContent: "space-between", gap: 8 }}>
        <Text style={st.title} accessibilityRole="header">Library</Text>
        <AppearanceToggle compact />
      </View>
      <Text style={st.body}>Finished stacks and master frames from your sessions.</Text>
      <View style={st.seg} accessibilityRole="tablist">
        {(["stacks", "masters"] as const).map((t) => (
          <Pressable key={t} onPress={() => setTab(t)} style={[st.segBtn, tab === t && st.segOn]} accessibilityRole="tab"
            accessibilityState={{ selected: tab === t }} testID={`lib-tab-${t}`}>
            <Text style={[st.segText, tab === t && st.segTextOn]}>{t === "stacks" ? "Stacks" : "Masters"}</Text>
          </Pressable>
        ))}
      </View>
      {lib === null ? <Text style={st.body}>Loading library…</Text> : null}
      {error ? <Text style={st.err}>{error}</Text> : null}
      {empty ? (
        <View style={st.empty} testID="library-empty">
          <Text style={st.section}>{tab === "stacks" ? "No finished stacks yet" : "No masters yet"}</Text>
          <Text style={st.body}>{tab === "stacks" ? "When a session finishes, its stack preview, integration time, and contributing rigs appear here." : "Close a party, then use Build final masters to publish wide and detail masters here."}</Text>
        </View>
      ) : null}
      {lib && tab === "stacks" ? lib.stacks.map((r: LibraryStack) => (
        <LibraryCard
          key={r.stack_id}
          testID={`lib-stack-${r.stack_id}`}
          title={r.target || r.party_name}
          artName={r.target || r.party_name}
          thumb={thumb(r.thumb_url)}
          date={r.date}
          meta={`${duration(r.integration_s)} · ${r.subs === 1 ? "1 sub" : `${r.subs} subs`}`}
          rigs={r.rig_names?.length ? dedupeRigNames(r.rig_names).join(" · ") : `${r.rigs} contributing ${r.rigs === 1 ? "rig" : "rigs"}`}
          onView={r.party_id ? () => router.push({ pathname: "/party/[id]", params: { id: String(r.party_id) } }) : undefined}
          onExport={r.share_url ? () => shareFile(r.stack_id, r.share_url!, `${(r.target || "stack").replace(/[^\w.-]+/g, "_")}_${r.stack_id}.jpg`, "image/jpeg") : undefined}
          busy={busy === r.stack_id}
          stackId={r.stack_id}
          partyId={r.party_id}
        />
      )) : null}
      {lib && tab === "masters" ? (
        <>
          {sortMasters(lib.masters).map((m: LibraryMaster, i: number) => (
            <LibraryCard
              key={`${m.stack_id}-${m.rig}-${m.kind}-${i}`}
              testID={`lib-master-${m.kind}`}
              title={MASTER_KIND_LABEL[m.kind]}
              artName={m.party_name}
              thumb={thumb(m.thumb_url)}
              date={m.date}
              meta={m.frames ? `${m.frames} frames${m.exptime_s ? ` · ${m.exptime_s}s` : ""}` : m.exptime_s ? `${m.exptime_s}s` : "Master built"}
              rigs={`${m.rig} · ${m.party_name}`}
              onView={m.party_id ? () => router.push({ pathname: "/party/[id]", params: { id: String(m.party_id) } }) : undefined}
              downloads={isFinalMasterKind(m.kind) ? FINAL_DOWNLOADS.filter((fmt) => m.downloads?.[fmt]).map((fmt) => ({
                key: `${m.stack_id}-${m.kind}-${fmt}`,
                label: fmt.toUpperCase(),
                onPress: () => shareFile(`${m.stack_id}-${m.kind}-${fmt}`, m.downloads![fmt]!, `${m.kind}_master.${fmt === "jpeg" ? "jpg" : fmt === "tiff" ? "tif" : fmt}`, fmt === "fits" ? "application/fits" : fmt === "tiff" ? "image/tiff" : fmt === "png" ? "image/png" : "image/jpeg"),
              })) : undefined}
              busy={busy?.startsWith(`${m.stack_id}-${m.kind}-`)}
            />
          ))}
          {lib.target_masters.map((t: TargetMasterRow) => (
            <LibraryCard
              key={`${t.target_id}-${t.channel}`}
              testID={`lib-target-${t.target_id}-${t.channel}`}
              title={`${t.target ?? "Target"} · ${t.channel}`}
              artName={t.target || ""}
              thumb={thumb(t.thumb_url)}
              date={t.date}
              meta={`${duration(t.integration_s)} · ${t.subs === 1 ? "1 sub" : `${t.subs} subs`}`}
              rigs="Target master"
              onExport={t.fits_url ? () => shareFile(`${t.target_id}${t.channel}`, t.fits_url!, `${(t.target || "target").replace(/[^\w.-]+/g, "_")}_${t.channel}.fits`, "application/fits") : undefined}
              busy={busy === `${t.target_id}${t.channel}`}
            />
          ))}
        </>
      ) : null}
    </ScrollView>
    </View>
  );
}

function LibraryCard({
  title, artName, thumb, date, meta, rigs, onView, onExport, downloads, busy, testID, stackId, partyId,
}: {
  title: string;
  artName: string;
  thumb?: { uri: string; headers?: Record<string, string> } | null;
  date: string | null;
  meta: string;
  rigs: string;
  onView?: () => void;
  onExport?: () => void;
  downloads?: { key: string; label: string; onPress: () => void }[];
  busy?: boolean;
  testID?: string;
  stackId?: string;
  partyId?: number | null;
}) {
  const art = cardArt[cardArtKey(artName, title)];
  return (
    <View style={st.card} testID={testID}>
      <View style={st.thumb}>
        {thumb ? <Image source={thumb} style={st.thumbImg} resizeMode="cover" /> : <Image source={art} style={st.thumbImg} resizeMode="cover" />}
      </View>
      <View style={st.cardBody}>
        <Text style={st.cardTitle}>{title}</Text>
        <Text style={st.body}>{date ? new Date(date).toLocaleString() : "Date unavailable"}</Text>
        <Text style={st.body}>{meta}</Text>
        <Text style={st.body}>{rigs}</Text>
        <View style={st.actions}>
          {onView ? (
            <Pressable style={st.secondary} onPress={onView} accessibilityRole="button" testID={testID ? `${testID}-view` : undefined}>
              <Text style={st.secondaryText}>View</Text>
            </Pressable>
          ) : null}
          {onExport ? (
            <Pressable style={st.primary} onPress={onExport} disabled={busy} accessibilityRole="button" testID={testID ? `${testID}-export` : undefined}>
              <Text style={st.primaryText}>{busy ? "…" : "Export"}</Text>
            </Pressable>
          ) : null}
          {stackId ? <NightEmergenceExport stackId={stackId} partyId={partyId} targetName={title} compact /> : null}
          {downloads?.map((item) => (
            <Pressable key={item.key} style={st.primary} onPress={item.onPress} disabled={busy} accessibilityRole="button" testID={testID ? `${testID}-${item.label.toLowerCase()}` : undefined}>
              <Text style={st.primaryText}>{busy ? "…" : item.label}</Text>
            </Pressable>
          ))}
        </View>
      </View>
    </View>
  );
}

const st = themedSheet(() => ({
  screen: { flex: 1, height: "100%", minHeight: 0, backgroundColor: phone.canvas },
  title: { color: phone.ink, fontSize: 28, lineHeight: 34, fontFamily: font.b, fontWeight: "700", marginBottom: 6 },
  section: { color: phone.ink, ...phoneType.section, fontFamily: font.b },
  body: { color: phone.body, ...phoneType.body, fontFamily: font.r },
  seg: { flexDirection: "row", backgroundColor: phone.selected, borderRadius: 10, padding: 3, marginTop: 12, marginBottom: 14 },
  segBtn: { flex: 1, minHeight: 32, borderRadius: 8, alignItems: "center", justifyContent: "center" },
  segOn: { backgroundColor: phone.surface, borderWidth: StyleSheet.hairlineWidth, borderColor: phone.line },
  segText: { color: phone.muted, fontFamily: font.b, fontSize: 13 },
  segTextOn: { color: phone.ink },
  empty: { paddingVertical: 16, gap: 8, marginTop: 8 },
  card: { flexDirection: "row", gap: 12, paddingVertical: 12, borderBottomWidth: StyleSheet.hairlineWidth, borderBottomColor: phone.hair },
  thumb: { width: 72, height: 72, borderRadius: 8, overflow: "hidden", backgroundColor: phone.liveCanvas },
  thumbImg: { width: "100%", height: "100%" },
  cardBody: { flex: 1, gap: 3 },
  cardTitle: { color: phone.ink, fontFamily: font.b, fontSize: 16 },
  actions: { flexDirection: "row", flexWrap: "wrap", gap: 8, marginTop: 6 },
  primary: { height: 28, minWidth: 64, paddingHorizontal: 12, borderRadius: 14, backgroundColor: phone.amber, alignItems: "center", justifyContent: "center" },
  primaryText: { color: phone.amberInk, fontFamily: font.b, fontSize: 13 },
  secondary: { height: 26, minWidth: 52, paddingHorizontal: 10, borderRadius: 13, backgroundColor: phone.selected, alignItems: "center", justifyContent: "center" },
  secondaryText: { color: phone.ink, fontFamily: font.sb, fontSize: 12 },
  err: { fontFamily: font.r, color: phone.live, marginTop: 8, fontSize: 15 },
}));

export default function LibraryScreen() {
  if (isDesktopHostShell()) return <StarboardLibrary />;
  return (
    <TabErrorBoundary name="Library">
      <PhoneLibrary />
    </TabErrorBoundary>
  );
}
