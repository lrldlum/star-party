// Screen 21 (SPEC §3.4, CDS Q6): Download all = the group master + every member's own master, one file per filter,
// named <target>_<date>_group_<filter>.fits / <target>_<date>_<member>_<filter>.fits. Checkboxes, the format
// segment, sizes, and the zip name; files grouped by filter when a party shot more than one.
import { File, Paths } from "expo-file-system";
import * as Sharing from "expo-sharing";
import { useMemo, useState } from "react";
import { Modal, Pressable, ScrollView, Text, View } from "react-native";
import { useSafeAreaInsets } from "react-native-safe-area-context";
import { byFilter, downloadAllQuery, zipName, type DlItem } from "./partyFeatures";
import { RigAvatar } from "./RigAvatar";
import { colors, font } from "./theme";
import { Icon, PrimaryButton, useBottomPad } from "./v5/ui";
import { themedSheet } from "./themedStyles";
import { LANDSCAPE_MODAL_ORIENTATIONS } from "./modalOrientations";

export type DlMember = DlItem & { bytes?: number | null; photo?: any; line?: string };
const FORMATS = [{ key: "fits", label: "FITS 32-bit", f: 1 }, { key: "tiff", label: "TIFF 16-bit", f: 0.5 }, { key: "jpeg", label: "JPEG", f: 0.04 }] as const;
const mb = (b: number) => (b >= 1e9 ? `${(b / 1e9).toFixed(1)} GB` : `${Math.max(1, Math.round(b / 1e6))} MB`);

export function DownloadAllSheet({ visible, onClose, stackId, server, headers, target, date, nightLabel, group, members, showMax = 4, testID = "dl-all-sheet" }: {
  visible: boolean; onClose: () => void; stackId: string; server: string; headers?: Record<string, string>; target: string; date: string; nightLabel: string;
  group: { subs: number; minutes: number; rigs: number; bytes?: number | null }; members: DlMember[]; showMax?: number; testID?: string;
}) {
  const ins = useSafeAreaInsets();
  const bpad = useBottomPad();
  const [format, setFormat] = useState<(typeof FORMATS)[number]["key"]>("fits");
  const [groupOn, setGroupOn] = useState(true);
  const [off, setOff] = useState<Set<string>>(new Set());
  const [more, setMore] = useState(false);
  const [busy, setBusy] = useState(false);
  const [note, setNote] = useState("");
  const f = FORMATS.find((x) => x.key === format)!.f;
  const avail = members.filter((m) => m.available);
  const memberIds = [...new Set(avail.map((m) => m.member!))];
  const chosen = memberIds.filter((id) => !off.has(id));
  const total = (groupOn ? group.bytes ?? 0 : 0) + avail.filter((m) => !off.has(m.member!)).reduce((n, m) => n + (m.bytes ?? 0), 0);
  const filters = useMemo(() => byFilter(avail), [avail]);
  const multi = Object.keys(filters).length > 1;
  const shown = more ? avail : avail.slice(0, showMax);
  const hidden = avail.slice(showMax);
  const toggle = (id: string) => setOff((s) => { const n = new Set(s); n.has(id) ? n.delete(id) : n.add(id); return n; });
  const name = zipName(target, date);

  async function go() {
    setBusy(true); setNote("");
    try {
      const url = `${server}/api/stacks/${stackId}/download-all?${downloadAllQuery({ group: groupOn, members: chosen }, memberIds, format)}`;
      const file = await File.downloadFileAsync(url, new File(Paths.cache, name), { headers });
      if (await Sharing.isAvailableAsync()) await Sharing.shareAsync(file.uri, { mimeType: "application/zip", dialogTitle: "Save masters", UTI: "public.zip-archive" });
      else setNote(`Saved ${name}`);
    } catch (e) {
      setNote(e instanceof Error ? e.message : "Download failed");
    } finally { setBusy(false); }
  }

  const Row = ({ on, onPress, icon, title, sub, badge, size, testID: t }: { on: boolean; onPress: () => void; icon: React.ReactNode; title: string; sub: string; badge?: { text: string; warn?: boolean }; size?: string; testID?: string }) => (
    <Pressable onPress={onPress} style={st.row} accessibilityRole="checkbox" accessibilityState={{ checked: on }} testID={t}>
      <View style={[st.box, on && st.boxOn]}>{on ? <Icon name="check" size={14} color="#0B1520" /> : null}</View>
      {icon}
      <View style={{ flex: 1, minWidth: 0 }}>
        <Text style={st.rowTitle} numberOfLines={1}>{title}</Text>
        <Text style={st.rowSub} numberOfLines={1}>{sub}</Text>
      </View>
      <View style={{ alignItems: "flex-end", gap: 4 }}>
        {badge ? <Text style={[st.badge, badge.warn ? st.badgeWarn : st.badgeOk]}>{badge.warn ? "⚠ " : ""}{badge.text}</Text> : null}
        {size ? <Text style={st.size}>{size}</Text> : null}
      </View>
    </Pressable>
  );

  return (
    <Modal visible={visible} transparent animationType="slide" onRequestClose={onClose} supportedOrientations={[...LANDSCAPE_MODAL_ORIENTATIONS]}>
      <Pressable style={st.scrim} onPress={onClose} />
      <View style={[st.sheet, { paddingBottom: bpad }]} testID={testID}>
        <View style={st.grab} />
        <View style={st.head}>
          <Text style={st.h1}>Download all</Text>
          <Pressable onPress={onClose} hitSlop={10} accessibilityRole="button"><Text style={st.done}>Done</Text></Pressable>
        </View>
        <Text style={st.lead}>{target} · {nightLabel} · group + every member's own master</Text>
        <ScrollView contentContainerStyle={{ paddingHorizontal: 16, paddingBottom: 8 }}>
          <View style={st.seg}>
            {FORMATS.map((x) => (
              <Pressable key={x.key} style={[st.segBtn, format === x.key && st.segOn]} onPress={() => setFormat(x.key)} testID={`dl-fmt-${x.key}`}>
                <Text style={[st.segText, format === x.key && { color: colors.ink }]}>{x.label}</Text>
              </Pressable>
            ))}
          </View>
          <View style={st.table}>
            <Row on={groupOn} onPress={() => setGroupOn((g) => !g)} testID="dl-group"
              icon={<View style={st.groupIco}><Icon name="layers" size={16} color={colors.pri} /></View>}
              title="Group master" sub={`${group.subs === 1 ? "1 sub" : `${group.subs} subs`} · ${Math.round(group.minutes)} min · ${group.rigs === 1 ? "1 rig" : `${group.rigs} rigs`}`} size={group.bytes ? mb(group.bytes * f) : undefined} />
            {shown.map((m) => (
              <Row key={m.id} on={!off.has(m.member!)} onPress={() => toggle(m.member!)} testID={`dl-member-${m.member}`}
                icon={<RigAvatar name={m.member_name ?? ""} photo={m.photo} size={34} />}
                title={`${m.member_name}'s master${multi ? ` · ${m.channel}` : ""}`} sub={m.line ?? `${(m.subs ?? 0) === 1 ? "1 sub" : `${m.subs ?? 0} subs`}`}
                badge={m.calibrated ? { text: "Flats ✓" } : { text: "No flats", warn: true }} size={m.bytes ? mb(m.bytes * f) : undefined} />
            ))}
            {hidden.length && !more ? (
              <Pressable onPress={() => setMore(true)} style={st.more} testID="dl-more">
                <Text style={st.moreText}>+ {[...new Set(hidden.map((h) => h.member_name))].join(", ")}{hidden.some((h) => h.bytes) ? ` · ${mb(hidden.reduce((n, h) => n + (h.bytes ?? 0), 0) * f)}` : ""}</Text>
              </Pressable>
            ) : null}
          </View>
          <View style={st.fileRow}><Icon name="tabs" size={14} color={colors.ink3} /><Text style={st.file} testID="dl-zip-name">{name}</Text></View>
          <Text style={st.rowSub}>Files: {target.replace(/\s+/g, "")}_{date}_group_&lt;filter&gt; and _&lt;member&gt;_&lt;filter&gt;, one per filter.</Text>
          {note ? <Text style={[st.rowSub, { color: colors.warn, marginTop: 6 }]}>{note}</Text> : null}
          <PrimaryButton title={`Download ${total ? `${mb(total * f)} ` : ""}zip`} onPress={go} busy={busy} disabled={!groupOn && !chosen.length} style={{ marginTop: 12 }} testID="dl-go" />
        </ScrollView>
      </View>
    </Modal>
  );
}

const st = themedSheet(() => ({
  scrim: { position: "absolute", left: 0, right: 0, top: 0, bottom: 0, backgroundColor: colors.backdrop },
  sheet: { position: "absolute", left: 0, right: 0, bottom: 0, maxHeight: "90%", backgroundColor: colors.sheet, borderTopLeftRadius: 22, borderTopRightRadius: 22, borderWidth: 1, borderColor: colors.hair, paddingTop: 8 },
  grab: { alignSelf: "center", width: 36, height: 5, borderRadius: 3, backgroundColor: colors.line2 },
  head: { flexDirection: "row", justifyContent: "space-between", alignItems: "center", paddingHorizontal: 16, paddingTop: 12 },
  h1: { color: colors.ink, fontFamily: font.xb, fontSize: 22 },
  done: { color: colors.acc, fontFamily: font.sb, fontSize: 17 },
  lead: { color: colors.ink2, fontFamily: font.r, fontSize: 13, paddingHorizontal: 16, marginTop: 2, marginBottom: 10 },
  seg: { flexDirection: "row", borderRadius: 22, borderWidth: 1, borderColor: colors.line2, padding: 3, backgroundColor: colors.glass, marginBottom: 12 },
  segBtn: { flex: 1, height: 34, borderRadius: 17, alignItems: "center", justifyContent: "center" },
  segOn: { backgroundColor: colors.surf3 },
  segText: { color: colors.ink2, fontFamily: font.sb, fontSize: 13.5 },
  table: { borderRadius: 16, borderWidth: 1, borderColor: colors.line, backgroundColor: colors.glass2, overflow: "hidden" },
  row: { flexDirection: "row", alignItems: "center", gap: 10, paddingHorizontal: 12, paddingVertical: 10, borderBottomWidth: 1, borderBottomColor: colors.line },
  box: { width: 22, height: 22, borderRadius: 6, borderWidth: 1.5, borderColor: colors.line2, alignItems: "center", justifyContent: "center" },
  boxOn: { backgroundColor: colors.acc, borderColor: colors.acc },
  groupIco: { width: 34, height: 34, borderRadius: 17, backgroundColor: "rgba(100,77,196,0.14)", alignItems: "center", justifyContent: "center" },
  rowTitle: { color: colors.ink, fontFamily: font.b, fontSize: 14.5 },
  rowSub: { color: colors.ink3, fontFamily: font.r, fontSize: 12 },
  badge: { fontFamily: font.b, fontSize: 11, paddingHorizontal: 7, paddingVertical: 2, borderRadius: 6, overflow: "hidden" },
  badgeOk: { color: colors.acc, backgroundColor: colors.accBg },
  badgeWarn: { color: colors.warn, backgroundColor: colors.warnBg },
  size: { color: colors.ink3, fontFamily: font.m, fontSize: 12 },
  more: { paddingVertical: 12, alignItems: "center" },
  moreText: { color: colors.acc, fontFamily: font.sb, fontSize: 13.5 },
  fileRow: { flexDirection: "row", alignItems: "center", gap: 6, marginTop: 12, marginBottom: 2 },
  file: { color: colors.ink2, fontFamily: font.m, fontSize: 12.5 },
}));
