// Per-member masters (SPEC §3, screens 16, 17, 19, 20, 21). The group master hero with the avatar switcher, every
// member's own master (their accepted subs only; Download all includes them), the host's in/out toggles with the
// uncalibrated banner (Exclude / Ask for flats / Keep), the exclude confirm + re-stack card + Undo, and the member
// view with their subs, ★ and points. Tapping a sub opens its Details (SubDetails, incl. the quiet offset row).
import { File, Paths } from "expo-file-system";
import * as Sharing from "expo-sharing";
import { useLocalSearchParams, useNavigation, useRouter } from "expo-router";
import { useCallback, useEffect, useLayoutEffect, useState } from "react";
import { Image, Modal, Pressable, ScrollView, StyleSheet, Switch, Text, useWindowDimensions, View } from "react-native";
import { useSafeAreaInsets } from "react-native-safe-area-context";
import { api } from "../../src/api";
import { DownloadAllSheet, type DlMember } from "../../src/DownloadAllSheet";
import {
  askForFlatsText, calBadges, membersBuilding, excludeLines, memberChannel, stars, subPointsLine, uncalibratedBanner, type GroupInfo, type MemberRow,
} from "../../src/partyFeatures";
import { formatStackWeightPct } from "../../src/stackWeight";
import { RigAvatar } from "../../src/RigAvatar";
import { SubDetails } from "../../src/SubDetails";
import { skyBrightnessLabel } from "../../src/skyBrightness";
import { colors, font } from "../../src/theme";
import { usePartyStack } from "../../src/usePartyStack";
import { Icon, useBottomPad } from "../../src/v5/ui";
import { themedSheet } from "../../src/themedStyles";
import { LANDSCAPE_MODAL_ORIENTATIONS } from "../../src/modalOrientations";

type Payload = { group: GroupInfo; members: MemberRow[]; exclude_members: string[] };
const time = (iso?: string | null) => (iso ? new Date(iso).toLocaleTimeString([], { hour: "numeric", minute: "2-digit" }) : "");

export default function PartyMasters() {
  const { party: partyId, member: initial, manage } = useLocalSearchParams<{ party: string; member?: string; manage?: string }>();
  const nav = useNavigation();
  const router = useRouter();
  const win = useWindowDimensions();
  const ins = useSafeAreaInsets();
  const bpad = useBottomPad();
  const [restack, setRestack] = useState<{ name: string; member: string; after: { subs: number }; version: number | null } | null>(null);
  const { party, stackId, server, headers, byId } = usePartyStack(partyId, restack ? 3000 : 0);
  const [data, setData] = useState<Payload | null>(null);
  const [sel, setSel] = useState<string>(initial || "group");
  const [subs, setSubs] = useState<any[]>([]);
  const [pts, setPts] = useState<number | null>(null);
  const [open, setOpen] = useState<string | null>(null);
  const [confirm, setConfirm] = useState<MemberRow | null>(null);
  const [kept, setKept] = useState(false);
  const [dlOpen, setDlOpen] = useState(false);
  const [dl, setDl] = useState<{ member_items: DlMember[]; date: string; target: string } | null>(null);
  const [toast, setToast] = useState("");
  const isHost = !!party?.is_host;
  const target = party?.target?.name ?? party?.stack?.name ?? "Masters";

  useLayoutEffect(() => { nav.setOptions({ title: `${target} · Masters` }); }, [nav, target]);
  const load = useCallback(async () => {
    if (!stackId) return;
    try { setData(await api(`/api/stacks/${stackId}/masters/members`)); } catch { /* keep the last */ }
  }, [stackId]);
  useEffect(() => { void load(); }, [load]);
  // QA 9b3ee71 F-2: the server builds member masters in the background; poll while any is queued or running.
  const building = membersBuilding(data?.members);
  useEffect(() => {
    if (!building) return;
    const t = setInterval(() => { void load(); }, 4000);
    return () => clearInterval(t);
  }, [building, load]);
  useEffect(() => {
    if (sel === "group" || !partyId) return;
    api(`/api/parties/${partyId}/leaderboard/${sel}/subs?sort=best`).then((r) => { setSubs(r.subs ?? []); setPts(r.total_points ?? null); }).catch(() => setSubs([]));
  }, [sel, partyId]);

  // The re-stack card goes away when the engine has written the new group master (the stack version moved on).
  const liveVersion = party?.stack?.stack_version ?? null;
  useEffect(() => {
    if (restack && restack.version != null && liveVersion != null && liveVersion > restack.version) {
      setRestack(null); setToast(`Group master re-stacked without ${restack.name}`); void load();
    }
  }, [liveVersion, restack, load]);
  const members = data?.members ?? [];
  const group = data?.group ?? { subs: party?.stack?.accepted_count ?? 0, minutes: (party?.stack?.total_exposure ?? 0) / 60, rigs: members.length };
  const cur = members.find((m) => m.member === sel) ?? null;
  const banner = isHost && !kept ? uncalibratedBanner(members) : null;
  const heroW = win.width - 32;
  const heroUri = !stackId ? null : cur
    ? `${server}/api/stacks/${stackId}/masters/member/${cur.member}/${memberChannel(cur)?.channel ?? "color"}/preview`
    : `${server}/api/stacks/${stackId}/masters/color/preview`;
  const av = (id: string) => byId[id]?.rig ?? null;

  async function setExcluded(m: MemberRow, excluded: boolean) {
    setConfirm(null);
    try {
      const r = await api(`/api/stacks/${stackId}/group/exclude`, { method: "POST", body: JSON.stringify({ member: m.member, excluded }) });
      if (excluded) { setRestack({ name: m.name, member: m.member, after: r.preview, version: party?.stack?.stack_version ?? null }); setToast(`${m.name} excluded · group re-stacking`); }
      else { setRestack(null); setToast(`${m.name} is back in the group master`); }
      void load();
    } catch (e) { setToast(e instanceof Error ? e.message : "Could not change the group."); }
  }
  async function askForFlats(m: MemberRow) {
    try { await api(`/api/parties/${partyId}/chat`, { method: "POST", body: JSON.stringify({ body: askForFlatsText(m.name) }) }); setToast(`Asked ${m.name} in chat`); }
    catch { setToast("Could not post in chat"); }
  }
  async function downloadMember(m: MemberRow) {
    const c = memberChannel(m)?.channel ?? "color";
    try {
      const name = `${(target || "master").replace(/[^A-Za-z0-9+._-]+/g, "")}_${m.name}_${c}.fits`;
      const file = await File.downloadFileAsync(`${server}/api/stacks/${stackId}/masters/member/${m.member}/${c}/fits`, new File(Paths.cache, name), { headers });
      if (await Sharing.isAvailableAsync()) await Sharing.shareAsync(file.uri, { mimeType: "application/fits", dialogTitle: `${m.name}'s master`, UTI: "public.data" });
    } catch (e) { setToast(e instanceof Error ? e.message : "Download failed"); }
  }
  async function openDownloads() {
    setDlOpen(true);
    try { const r = await api(`/api/stacks/${stackId}/downloads`); setDl({ member_items: r.member_items ?? [], date: r.date ?? "", target: r.target ?? target }); } catch { /* sheet shows the group only */ }
  }

  const switcher = (
    <ScrollView horizontal showsHorizontalScrollIndicator={false} contentContainerStyle={st.switcher} testID="masters-switcher">
      <Pressable onPress={() => setSel("group")} style={st.swItem} testID="sw-group" accessibilityRole="tab" accessibilityState={{ selected: sel === "group" }}>
        <View style={[st.groupAv, sel === "group" && st.ringOn]}><Icon name="layers" size={20} color={colors.pri} /></View>
        <Text style={[st.swName, sel === "group" && { color: colors.ink }]}>Group</Text>
      </Pressable>
      <View style={st.swSep} />
      {members.map((m) => (
        <Pressable key={m.member} onPress={() => setSel(m.member)} style={st.swItem} testID={`sw-${m.member}`} accessibilityRole="tab" accessibilityState={{ selected: sel === m.member }}>
          <View>
            <RigAvatar name={m.name} photo={av(m.member)?.photo} size={46} ring={sel === m.member ? colors.pri : undefined} ringGap={2} />
            <View style={[st.calDot, { backgroundColor: m.calibration?.flat ? colors.acc : colors.warn }]} />
          </View>
          <Text style={[st.swName, sel === m.member && { color: colors.ink }]} numberOfLines={1}>{m.name}</Text>
        </Pressable>
      ))}
    </ScrollView>
  );

  const memberRow = (m: MemberRow, toggles: boolean) => {
    const rig = av(m.member);
    const out = (data?.exclude_members ?? []).includes(m.member);
    return (
      <Pressable key={m.member} style={st.mRow} onPress={() => (toggles ? null : setSel(m.member))} testID={`m-row-${m.member}`}>
        <RigAvatar name={m.name} photo={rig?.photo} size={40} />
        <View style={{ flex: 1, minWidth: 0, opacity: out ? 0.55 : 1 }}>
          <Text style={st.mName} numberOfLines={1}>{m.name} <Text style={st.mMeta}>{m.subs} subs · {Math.round(m.minutes)} min</Text></Text>
          <Text style={st.mRig} numberOfLines={1}>{out ? "Excluded from group" : [rig?.camera, rig?.telescope].filter(Boolean).join(" · ")}</Text>
          {skyBrightnessLabel(m.sky) ? <Text style={st.mRig} testID={`m-sky-${m.member}`}>{skyBrightnessLabel(m.sky)}</Text> : null}
          <View style={st.badges}>
            {calBadges(m.calibration).map((b) => <Text key={b.label} style={[st.badge, b.tone === "ok" ? st.ok : b.tone === "warn" ? st.warn : st.muted]}>{b.tone === "warn" ? "⚠ " : ""}{b.label}</Text>)}
          </View>
        </View>
        {toggles ? (
          <Switch value={!out} onValueChange={(v) => (v ? setExcluded(m, false) : setConfirm(m))} trackColor={{ true: colors.acc, false: colors.line2 }} thumbColor="#fff" testID={`m-toggle-${m.member}`} />
        ) : <Icon name="chev" size={16} color={colors.ink3} />}
      </Pressable>
    );
  };

  const toggles = isHost && (manage === "1" || !!banner || !!restack);
  const ch = cur ? memberChannel(cur) : null;
  return (
    <View style={st.screen}>
      <ScrollView contentContainerStyle={{ padding: 16, paddingBottom: 110 + ins.bottom }}>
        <View style={[st.hero, { width: heroW, height: Math.round(heroW * 0.6) }]} testID="masters-hero">
          {heroUri ? <Image source={{ uri: heroUri, headers }} style={StyleSheet.absoluteFill} resizeMode="cover" /> : null}
          <View style={st.heroTag}>
            {cur ? <RigAvatar name={cur.name} photo={av(cur.member)?.photo} size={18} /> : <Icon name="layers" size={13} color={colors.pri} />}
            <Text style={[st.heroTagText, !cur && { color: colors.pri }]}>{cur ? `${cur.name} · ${av(cur.member)?.camera ?? ""} · ${av(cur.member)?.telescope ?? ""}` : `GROUP · ${group.subs} subs · ${Math.round(group.minutes)} min · ${group.rigs} rigs`}</Text>
          </View>
          <View style={st.expand}><Icon name="expand" size={14} color={colors.ink} /></View>
        </View>

        {restack ? (
          <View style={st.restack} testID="restack-card">
            <View style={{ flexDirection: "row", alignItems: "center", gap: 8 }}>
              <Icon name="layers" size={15} color={colors.pri} />
              <Text style={st.restackTitle}>Re-stacking group master</Text>
              <Text style={[st.restackSub, { color: colors.pri }]}>Working…</Text>
            </View>
            <Text style={st.restackSub}>Without {restack.name} · {restack.after?.subs} subs{restack.version != null ? ` · v${restack.version} → v${restack.version + 1}` : ""}</Text>
            <View style={st.bar}><View style={[st.barFill, { width: "35%", opacity: 0.8 }]} /></View>
          </View>
        ) : null}

        {banner && sel === "group" ? (
          <View style={st.warnCard} testID="uncal-banner">
            <View style={{ flexDirection: "row", gap: 8, alignItems: "center" }}><Icon name="alertc" size={16} color={colors.warn} /><Text style={st.warnTitle}>{banner.title}</Text></View>
            <Text style={st.warnBody}>{banner.body}</Text>
            <View style={{ flexDirection: "row", gap: 8, marginTop: 6 }}>
              <Pressable style={[st.pill, { borderColor: colors.warn }]} onPress={() => setConfirm(banner.member)} testID="banner-exclude"><Text style={[st.pillText, { color: colors.warn }]}>Exclude</Text></Pressable>
              <Pressable style={st.pill} onPress={() => askForFlats(banner.member)} testID="banner-ask"><Icon name="send" size={12} color={colors.ink} /><Text style={st.pillText}>Ask for flats</Text></Pressable>
              <Pressable style={st.pill} onPress={() => setKept(true)} testID="banner-keep"><Text style={st.pillText}>Keep</Text></Pressable>
            </View>
          </View>
        ) : null}

        {switcher}

        {cur ? (
          <View testID="member-master">
            <View style={st.memberStrip}>
              {calBadges(cur.calibration).map((b) => <Text key={b.label} style={[st.badge, b.tone === "ok" ? st.ok : b.tone === "warn" ? st.warn : st.muted]}>{b.tone === "warn" ? "⚠ " : ""}{b.label}</Text>)}
              <Text style={st.stripMeta}>{cur.subs} subs · {Math.round(cur.minutes)} min · {ch?.channel === "color" ? "Color" : ch?.channel === "L" ? "Lum" : ch?.channel ?? ""}</Text>
            </View>
            <View style={st.listHead}>
              <Text style={st.label}>{cur.name.toUpperCase()}'S SUBS{pts != null ? ` · ${Math.round(pts)} PTS` : ""}</Text>
              <Text style={[st.label, { color: colors.acc }]}>BEST FIRST ▾</Text>
            </View>
            <View style={st.card}>
              {subs.map((s, i) => (
                <View key={s.id} style={[i < subs.length - 1 && st.sep]}>
                  <Pressable style={st.subRow} onPress={() => setOpen(open === s.id ? null : s.id)} testID={`sub-row-${i}`}>
                    <View style={st.thumb}>
                      <Image source={{ uri: server + s.thumb_url, headers }} style={StyleSheet.absoluteFill} />
                      {s.stars ? <Text style={st.thumbStar}>★ {s.stars}</Text> : null}
                    </View>
                    <View style={{ flex: 1 }}>
                      <Text style={st.subTitle}>Sub #{subs.length - i > 0 ? s.index ?? i + 1 : i + 1} <Text style={st.subTime}>{time(s.time ?? s.received_at)}</Text></Text>
                      <Text style={st.subPts}>{subPointsLine(s).replace(/= (\d+) pts$/, "= ")}<Text style={{ color: colors.pri, fontFamily: font.b }}>{Math.round(s.points)} pts</Text></Text>
                    </View>
                    <Text style={st.weightPill} testID={`sub-stack-weight-${i}`}>Stack weight {formatStackWeightPct(s)}</Text>
                    <Icon name={open === s.id ? "chevu" : "chev"} size={14} color={colors.ink3} />
                  </Pressable>
                  {open === s.id ? (
                    <View style={{ paddingHorizontal: 12, paddingBottom: 8 }}>
                      <SubDetails sub={{ exptime_s: s.exptime_s ?? Math.round((s.minutes ?? 0) * 60), filter: s.filter ?? null, gain: s.gain, temp_c: s.temp_c, fwhm_px: s.fwhm_px, fwhm_as: s.fwhm_as, star_count: s.star_count, calibrated: s.calibrated ?? [], offset: s.offset, stack_weight_pct: s.stack_weight_pct, weight_breakdown: s.weight_breakdown }} />
                    </View>
                  ) : null}
                </View>
              ))}
              {!subs.length ? <Text style={[st.mRig, { padding: 14 }]}>No rated subs yet.</Text> : null}
            </View>
          </View>
        ) : (
          <>
            <View style={st.listHead}>
              <Text style={st.label}>{toggles ? "IN THE GROUP MASTER" : "EACH MEMBER'S OWN MASTER"}</Text>
              {isHost ? <Pressable onPress={() => router.setParams({ manage: toggles ? "0" : "1" })} testID="manage-toggle"><Text style={[st.label, { color: colors.pri }]}>HOST</Text></Pressable> : null}
            </View>
            <View style={st.card} testID="member-list">{members.map((m) => memberRow(m, toggles))}</View>
          </>
        )}
      </ScrollView>

      {toast ? (
        <View style={[st.toast, { bottom: 84 + ins.bottom }]} testID="masters-toast">
          <Icon name="check" size={14} color={colors.acc} />
          <Text style={st.toastText} numberOfLines={1}>{toast}</Text>
          {restack ? <Pressable onPress={() => { const m = members.find((x) => x.member === restack.member); if (m) void setExcluded(m, false); }} testID="toast-undo"><Text style={st.undo}>Undo</Text></Pressable> : null}
        </View>
      ) : null}

      <View style={[st.dock, { paddingBottom: bpad }]}>
        {cur && !cur.calibration?.flat ? (
          <Pressable style={st.ghost} onPress={() => askForFlats(cur)} testID="ask-flats"><Icon name="send" size={16} color={colors.ink} /><Text style={st.ghostText}>Ask for flats</Text></Pressable>
        ) : (
          <Pressable style={st.ghost} onPress={() => router.push({ pathname: "/party/compare", params: { party: partyId, a: cur?.member ?? members.find((m) => !m.calibration?.flat)?.member ?? members[0]?.member ?? "", b: "group" } })} testID="open-compare">
            <Icon name="tabs" size={16} color={colors.ink} /><Text style={st.ghostText}>Compare</Text>
          </Pressable>
        )}
        <Pressable style={st.primary} onPress={() => (cur ? void downloadMember(cur) : openDownloads())} testID={cur ? "member-download" : "download-all"}>
          <Icon name="upload" size={16} color={colors.priInk} style={{ transform: [{ rotate: "180deg" }] }} />
          <Text style={st.primaryText}>{cur ? `${cur.name}'s master` : "Download all"}</Text>
        </Pressable>
      </View>

      <Modal visible={!!confirm} transparent animationType="slide" onRequestClose={() => setConfirm(null)} supportedOrientations={[...LANDSCAPE_MODAL_ORIENTATIONS]}>
        <Pressable style={st.scrim} onPress={() => setConfirm(null)} />
        {confirm ? (() => {
          const e = excludeLines(confirm, group as GroupInfo);
          return (
            <View style={[st.sheet, { paddingBottom: bpad }]} testID="exclude-sheet">
              <View style={st.grab} />
              <View style={{ flexDirection: "row", gap: 10, alignItems: "center", marginTop: 10 }}>
                <RigAvatar name={confirm.name} photo={av(confirm.member)?.photo} size={34} />
                <Text style={st.sheetTitle}>{e.title}</Text>
              </View>
              <View style={[st.card, { marginTop: 12, padding: 12, gap: 8 }]}>
                {e.lines.map((l, i) => (
                  <View key={l} style={{ flexDirection: "row", gap: 8, alignItems: "center" }}>
                    <Icon name={i === 0 ? "x" : i === 1 ? "layers" : i === 2 ? "check" : "retry"} size={13} color={i === 2 ? colors.acc : colors.ink2} />
                    <Text style={[st.mRig, { color: colors.ink2 }]}>{l}</Text>
                  </View>
                ))}
              </View>
              <Text style={[st.mRig, { marginTop: 10 }]}>{e.foot}</Text>
              <Pressable style={[st.primary, { marginTop: 12, flex: 0, height: 52 }]} onPress={() => setExcluded(confirm, true)} testID="exclude-confirm"><Text style={st.primaryText}>Exclude & re-stack</Text></Pressable>
              <Pressable onPress={() => setConfirm(null)} style={{ alignItems: "center", paddingVertical: 12 }} testID="exclude-cancel"><Text style={st.ghostText}>Cancel</Text></Pressable>
            </View>
          );
        })() : null}
      </Modal>

      {stackId ? (
        <DownloadAllSheet visible={dlOpen} onClose={() => setDlOpen(false)} stackId={stackId} server={server} headers={headers}
          target={dl?.target ?? target} date={dl?.date ?? ""} nightLabel={party?.night_label ?? ""}
          group={{ ...group, bytes: (data?.group as any)?.bytes ?? null }}
          members={(dl?.member_items ?? []).map((it) => ({ ...it, photo: av(it.member!)?.photo, line: [av(it.member!)?.camera, av(it.member!)?.telescope].filter(Boolean).join(" · ") }))} />
      ) : null}
    </View>
  );
}

const st = themedSheet(() => ({
  screen: { flex: 1, backgroundColor: colors.bg },
  hero: { borderRadius: 12, overflow: "hidden", backgroundColor: "#000000" },
  heroTag: { position: "absolute", left: 10, bottom: 10, flexDirection: "row", alignItems: "center", gap: 6, backgroundColor: colors.hud, borderRadius: 13, paddingHorizontal: 9, paddingVertical: 4, maxWidth: "80%" },
  heroTagText: { color: colors.ink, fontFamily: font.b, fontSize: 11.5 },
  expand: { position: "absolute", right: 10, bottom: 10, width: 28, height: 28, borderRadius: 14, backgroundColor: colors.hud, alignItems: "center", justifyContent: "center" },
  switcher: { gap: 10, paddingVertical: 12, alignItems: "flex-start" },
  swItem: { alignItems: "center", width: 54, gap: 4 },
  groupAv: { width: 50, height: 50, borderRadius: 25, backgroundColor: "rgba(100,77,196,0.12)", alignItems: "center", justifyContent: "center", borderWidth: 1.5, borderColor: colors.line2 },
  ringOn: { borderColor: colors.pri },
  swSep: { width: 1, height: 40, backgroundColor: colors.line2, marginTop: 6 },
  swName: { color: colors.ink3, fontFamily: font.sb, fontSize: 11.5 },
  calDot: { position: "absolute", right: 1, bottom: 1, width: 11, height: 11, borderRadius: 6, borderWidth: 2, borderColor: colors.bg },
  listHead: { flexDirection: "row", justifyContent: "space-between", alignItems: "center", marginTop: 4, marginBottom: 8 },
  label: { color: colors.ink3, fontFamily: font.b, fontSize: 11.5, letterSpacing: 1.15 },
  card: { borderRadius: 16, borderWidth: 1, borderColor: colors.line, backgroundColor: colors.glass2, overflow: "hidden" },
  sep: { borderBottomWidth: 1, borderBottomColor: colors.line },
  mRow: { flexDirection: "row", alignItems: "center", gap: 12, paddingHorizontal: 12, paddingVertical: 10, borderBottomWidth: 1, borderBottomColor: colors.line },
  mName: { color: colors.ink, fontFamily: font.b, fontSize: 15 },
  mMeta: { color: colors.ink3, fontFamily: font.r, fontSize: 12.5 },
  mRig: { color: colors.ink3, fontFamily: font.r, fontSize: 12.5 },
  badges: { flexDirection: "row", gap: 6, marginTop: 4 },
  badge: { fontFamily: font.b, fontSize: 11, paddingHorizontal: 7, paddingVertical: 2, borderRadius: 6, overflow: "hidden" },
  ok: { color: colors.acc, backgroundColor: colors.accBg },
  warn: { color: colors.warn, backgroundColor: colors.warnBg },
  muted: { color: colors.ink3, backgroundColor: colors.surf2 },
  memberStrip: { flexDirection: "row", alignItems: "center", gap: 6, borderRadius: 14, borderWidth: 1, borderColor: colors.line, backgroundColor: colors.glass2, paddingHorizontal: 12, paddingVertical: 10, marginBottom: 12 },
  stripMeta: { color: colors.ink2, fontFamily: font.m, fontSize: 12.5, marginLeft: "auto" },
  subRow: { flexDirection: "row", alignItems: "center", gap: 12, paddingHorizontal: 12, paddingVertical: 8 },
  thumb: { width: 40, height: 40, borderRadius: 9, overflow: "hidden", backgroundColor: colors.surf3 },
  thumbStar: { position: "absolute", left: 2, bottom: 2, color: colors.pri2, fontFamily: font.b, fontSize: 9.5, backgroundColor: colors.hud, paddingHorizontal: 3, borderRadius: 4, overflow: "hidden" },
  subTitle: { color: colors.ink, fontFamily: font.b, fontSize: 14.5 },
  subTime: { color: colors.ink3, fontFamily: font.r, fontSize: 12.5 },
  subPts: { color: colors.ink2, fontFamily: font.r, fontSize: 12.5, marginTop: 1 },
  weightPill: { color: colors.pri, fontFamily: font.sb, fontSize: 11, borderWidth: 1, borderColor: colors.line, borderRadius: 999, paddingHorizontal: 7, paddingVertical: 3, overflow: "hidden" },
  warnCard: { marginTop: 12, borderRadius: 16, borderWidth: 1, borderColor: "rgba(246,203,98,0.5)", backgroundColor: colors.warnBg, padding: 12, gap: 4 },
  warnTitle: { color: colors.ink, fontFamily: font.b, fontSize: 14.5, flex: 1 },
  warnBody: { color: colors.ink2, fontFamily: font.r, fontSize: 12.5, lineHeight: 17 },
  pill: { flexDirection: "row", alignItems: "center", gap: 5, height: 32, borderRadius: 16, borderWidth: 1, borderColor: colors.line2, paddingHorizontal: 12, backgroundColor: colors.glass },
  pillText: { color: colors.ink, fontFamily: font.b, fontSize: 13 },
  restack: { marginTop: 12, borderRadius: 14, borderWidth: 1, borderColor: "rgba(100,77,196,0.45)", backgroundColor: "rgba(100,77,196,0.08)", padding: 12, gap: 4 },
  restackTitle: { color: colors.ink, fontFamily: font.b, fontSize: 14, flex: 1 },
  restackSub: { color: colors.ink2, fontFamily: font.r, fontSize: 12 },
  bar: { height: 3, borderRadius: 2, backgroundColor: colors.track, marginTop: 4 },
  barFill: { height: 3, borderRadius: 2, backgroundColor: colors.pri },
  dock: { position: "absolute", left: 0, right: 0, bottom: 0, flexDirection: "row", gap: 10, paddingHorizontal: 16, paddingTop: 10, backgroundColor: colors.surf, borderTopWidth: 1, borderTopColor: colors.line },
  ghost: { flex: 1, height: 52, borderRadius: 26, borderWidth: 1, borderColor: colors.line2, backgroundColor: colors.glass, flexDirection: "row", alignItems: "center", justifyContent: "center", gap: 8 },
  ghostText: { color: colors.ink, fontFamily: font.b, fontSize: 16 },
  primary: { flex: 1, height: 52, borderRadius: 26, backgroundColor: colors.pri, flexDirection: "row", alignItems: "center", justifyContent: "center", gap: 8 },
  primaryText: { color: colors.priInk, fontFamily: font.b, fontSize: 16 },
  toast: { position: "absolute", left: 16, right: 16, flexDirection: "row", alignItems: "center", gap: 8, borderRadius: 14, backgroundColor: colors.surf2, borderWidth: 1, borderColor: colors.line2, paddingHorizontal: 14, paddingVertical: 10 },
  toastText: { color: colors.ink, fontFamily: font.sb, fontSize: 13.5, flex: 1 },
  undo: { color: colors.pri, fontFamily: font.b, fontSize: 14 },
  scrim: { position: "absolute", left: 0, right: 0, top: 0, bottom: 0, backgroundColor: colors.backdrop },
  sheet: { position: "absolute", left: 0, right: 0, bottom: 0, backgroundColor: colors.sheet, borderTopLeftRadius: 22, borderTopRightRadius: 22, borderWidth: 1, borderColor: colors.hair, paddingTop: 8, paddingHorizontal: 16 },
  grab: { alignSelf: "center", width: 36, height: 5, borderRadius: 3, backgroundColor: colors.line2 },
  sheetTitle: { color: colors.ink, fontFamily: font.b, fontSize: 18, flex: 1 },
}));
