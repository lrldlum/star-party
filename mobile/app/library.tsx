// Masters & Library: finished stacks and master frames from past (and tonight's) sessions, apart from the
// party list. Segmented Stacks | Masters, grouped by session date, each row with a thumb and share.
import { File, Paths } from "expo-file-system";
import * as Sharing from "expo-sharing";
import { useRouter } from "expo-router";
import { useEffect, useState } from "react";
import { Image, Platform, Pressable, ScrollView, Share, StyleSheet, Text, View } from "react-native";
import { getServer, getToken } from "../src/api";
import { getLibrary, type LibraryMaster, type LibraryStack, type TargetMasterRow } from "../src/parties";
import { duration, groupByDay } from "../src/libraryUtils";
import { MASTER_KIND_CHIP, MASTER_KIND_LABEL, sortMasters } from "../src/calibrationStatus";
import { colors, font } from "../src/theme";
import { withV5 } from "../src/v5/withV5";
import { isDesktopHostShell } from "../src/hosting";
import { StarboardLibrary } from "../src/StarboardLibrary";

type Lib = Awaited<ReturnType<typeof getLibrary>>;

function Library() {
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
    <ScrollView style={st.screen} contentContainerStyle={{ padding: 16, paddingBottom: 60 }}>
      <Text style={st.kicker}>YOUR SESSIONS</Text>
      <Text style={st.title} accessibilityRole="header">Library</Text>
      <View style={st.seg} accessibilityRole="tablist">
        {(["stacks", "masters"] as const).map((t) => (
          <Pressable key={t} onPress={() => setTab(t)} style={[st.segBtn, tab === t && st.segOn]} accessibilityRole="tab"
            accessibilityState={{ selected: tab === t }} testID={`lib-tab-${t}`}>
            <Text style={[st.segText, tab === t && st.segTextOn]}>{t === "stacks" ? "☆ Stacks" : "≋ Masters"}</Text>
          </Pressable>
        ))}
      </View>
      {lib === null ? <Text style={st.muted}>Loading…</Text> : null}
      {error ? <Text style={st.err}>{error}</Text> : null}
      {empty ? <Text style={[st.muted, { marginTop: 24, textAlign: "center" }]} testID="library-empty">Finished stacks and master frames from past sessions show up here.</Text> : null}
      {lib && tab === "stacks" ? groupByDay(lib.stacks).map((g) => (
        <View key={g.day}>
          <Text style={st.day}>{g.day}</Text>
          {g.rows.map((r: LibraryStack) => (
            <Row key={r.stack_id} thumb={thumb(r.thumb_url)} testID={`lib-stack-${r.stack_id}`}
              title={r.target || r.party_name} sub={`${r.party_name}${r.rigs ? ` · ${r.rigs} ${r.rigs === 1 ? "rig" : "rigs"}` : ""}`}
              meta={`${duration(r.integration_s)} · ${r.subs} subs`}
              onOpen={r.party_id ? () => router.push({ pathname: "/party/[id]", params: { id: String(r.party_id) } }) : undefined}
              onShare={r.share_url ? () => shareFile(r.stack_id, r.share_url!, `${(r.target || "stack").replace(/[^\w.-]+/g, "_")}_${r.stack_id}.jpg`, "image/jpeg") : undefined}
              busy={busy === r.stack_id} />
          ))}
        </View>
      )) : null}
      {lib && tab === "masters" ? (
        <>
          {groupByDay(lib.masters).map((g) => (
            <View key={g.day}>
              <Text style={st.day}>{g.day}</Text>
              {sortMasters(g.rows).map((m: LibraryMaster, i: number) => (
                <Row key={`${m.stack_id}-${m.rig}-${m.kind}-${i}`} icon={MASTER_KIND_CHIP[m.kind]} testID={`lib-master-${m.kind}`}
                  title={MASTER_KIND_LABEL[m.kind]} sub={`${m.rig} · ${m.party_name}`}
                  meta={m.frames ? `${m.frames} frames${m.exptime_s ? ` · ${m.exptime_s}s` : ""}` : m.exptime_s ? `${m.exptime_s}s` : "built"}
                  onOpen={m.party_id ? () => router.push({ pathname: "/party/[id]", params: { id: String(m.party_id) } }) : undefined} />
              ))}
            </View>
          ))}
          {lib.target_masters.length ? <Text style={st.day}>TARGET MASTERS</Text> : null}
          {lib.target_masters.map((t: TargetMasterRow) => (
            <Row key={`${t.target_id}-${t.channel}`} thumb={thumb(t.thumb_url)} testID={`lib-target-${t.target_id}-${t.channel}`}
              title={`${t.target ?? "Target"} · ${t.channel}`} sub={t.date ? new Date(t.date).toLocaleDateString() : ""}
              meta={`${duration(t.integration_s)} · ${t.subs} subs`}
              onShare={t.fits_url ? () => shareFile(`${t.target_id}${t.channel}`, t.fits_url!, `${(t.target || "target").replace(/[^\w.-]+/g, "_")}_${t.channel}.fits`, "application/fits") : undefined}
              busy={busy === `${t.target_id}${t.channel}`} />
          ))}
        </>
      ) : null}
    </ScrollView>
  );
}

function Row({ thumb, icon, title, sub, meta, onOpen, onShare, busy, testID }: {
  thumb?: { uri: string; headers?: Record<string, string> } | null; icon?: string; title: string; sub: string; meta: string;
  onOpen?: () => void; onShare?: () => void; busy?: boolean; testID?: string;
}) {
  return (
    <Pressable style={st.row} onPress={onOpen} disabled={!onOpen} testID={testID} accessibilityRole="button">
      <View style={st.thumb}>
        {thumb ? <Image source={thumb} style={{ width: 62, height: 62 }} resizeMode="cover" /> : <Text style={st.thumbIcon}>{icon ?? "✦"}</Text>}
      </View>
      <View style={{ flex: 1 }}>
        <Text style={st.rowTitle} numberOfLines={1}>{title}</Text>
        <Text style={st.muted} numberOfLines={1}>{sub}</Text>
        <Text style={st.muted}>{meta}</Text>
      </View>
      {onShare ? (
        <Pressable style={st.share} onPress={onShare} disabled={busy} accessibilityLabel={`Share ${title}`} testID={testID ? `${testID}-share` : undefined} hitSlop={6}>
          <Text style={st.shareIcon}>{busy ? "…" : "⇪"}</Text>
        </Pressable>
      ) : onOpen ? <Text style={st.chev}>›</Text> : null}
    </Pressable>
  );
}

const st = StyleSheet.create({
  screen: { flex: 1, backgroundColor: "transparent" },
  kicker: { color: colors.amber, letterSpacing: 1.4, fontSize: 12, fontFamily: font.xb },
  title: { color: colors.ink, fontSize: 30, fontFamily: font.xb, marginBottom: 12 },
  seg: { flexDirection: "row", backgroundColor: colors.glass2, borderRadius: 16, borderWidth: 1, borderColor: colors.line, padding: 4, marginBottom: 8 },
  segBtn: { flex: 1, minHeight: 44, borderRadius: 10, alignItems: "center", justifyContent: "center" },
  segOn: { backgroundColor: colors.glass2, borderWidth: 1, borderColor: colors.line },
  segText: { color: colors.muted, fontFamily: font.b, fontSize: 16 },
  segTextOn: { fontFamily: font.r, color: colors.ink },
  day: { color: colors.muted, fontFamily: font.xb, letterSpacing: 1, fontSize: 13, marginTop: 18, paddingBottom: 6, borderBottomWidth: 1, borderBottomColor: colors.line },
  row: { flexDirection: "row", alignItems: "center", gap: 12, paddingVertical: 12, borderBottomWidth: 1, borderBottomColor: colors.line },
  thumb: { width: 62, height: 62, borderRadius: 16, overflow: "hidden", backgroundColor: colors.glass2, borderWidth: 1, borderColor: colors.line, alignItems: "center", justifyContent: "center" },
  thumbIcon: { color: colors.teal, fontSize: 22, fontFamily: font.xb },
  rowTitle: { color: colors.ink, fontFamily: font.b, fontSize: 17 },
  muted: { fontFamily: font.r, color: colors.muted, marginTop: 1 },
  share: { width: 48, height: 48, borderRadius: 16, borderWidth: 1, borderColor: colors.line, alignItems: "center", justifyContent: "center", backgroundColor: colors.glass2 },
  shareIcon: { fontFamily: font.r, color: colors.teal, fontSize: 20 },
  chev: { fontFamily: font.r, color: colors.muted, fontSize: 22 },
  err: { fontFamily: font.r, color: colors.rose, marginTop: 8 },
});

const PhoneLibrary = withV5(Library, { art: "app" });

export default function LibraryScreen() {
  return isDesktopHostShell() ? <StarboardLibrary /> : <PhoneLibrary />;
}
