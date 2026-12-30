// Member rig sheet (02) and My rig sheet (10): 112 pt photo, name + HOST / YOU, camera, scope, calibration badges,
// the rig table (camera, telescope, mount, filter, image scale · FOV) and this party's subs / minutes / points.
import { Modal, Pressable, ScrollView, Text, View } from "react-native";
import { useSafeAreaInsets } from "react-native-safe-area-context";
import { BortleChip } from "./BortleChip";
import { skyBrightnessDetail } from "./skyBrightness";
import { opticsLine, scopeDetail, type AvatarMember } from "./avatar";
import { calibrationBadges } from "./calibrationStatus";
import { RigAvatar } from "./RigAvatar";
import { colors, font } from "./theme";
import { Icon, useBottomPad } from "./v5/ui";
import { themedSheet } from "./themedStyles";
import { LANDSCAPE_MODAL_ORIENTATIONS } from "./modalOrientations";

export type RigSheetData = AvatarMember & { is_you?: boolean; party?: { subs?: number; minutes?: number; points?: number | null } | null };

export function RigSheet({ data, onClose, onEdit, testID = "rig-sheet" }: { data: RigSheetData | null; onClose: () => void; onEdit?: () => void; testID?: string }) {
  const ins = useSafeAreaInsets();
  const bpad = useBottomPad();
  if (!data) return null;
  const rig = data.rig;
  const you = !!data.is_you;
  const badges = calibrationBadges(data.calibration);
  const optics = opticsLine(rig);
  const rows: [string, string, boolean?][] = rig ? [
    ["Camera", rig.camera || "—"],
    ["Telescope", scopeDetail(rig) || rig.telescope || "—"],
    ["Mount", rig.mount || "—"],
    ["Filter", rig.filter || "None"],
    ...(optics ? [["Image scale · FOV", optics, true] as [string, string, boolean]] : []),
  ] : [];
  const p = data.party;
  return (
    <Modal visible transparent animationType="slide" onRequestClose={onClose} supportedOrientations={[...LANDSCAPE_MODAL_ORIENTATIONS]}>
      <Pressable style={st.scrim} onPress={onClose} testID={`${testID}-scrim`} />
      <View style={[st.sheet, { paddingBottom: bpad }]} testID={testID}>
        <View style={st.grab} />
        <Pressable onPress={onClose} style={st.done} hitSlop={10} accessibilityRole="button"><Text style={st.doneText}>Done</Text></Pressable>
        <ScrollView contentContainerStyle={{ paddingHorizontal: 16 }}>
          <View style={st.head}>
            <RigAvatar name={data.display_name} photo={rig?.photo} blurhash={rig?.blurhash} size={112} ring={you ? colors.acc : colors.line2} ringGap={3} />
            <View style={{ flex: 1, minWidth: 0, gap: 3 }}>
              <View style={{ flexDirection: "row", alignItems: "center", gap: 6, flexWrap: "wrap" }}>
                <Text style={st.name} numberOfLines={1}>{data.display_name}</Text>
                <BortleChip bortle={data.bortle?.bortle} source={data.bortle?.source} size="md" testID={`${testID}-bortle`} />
                {skyBrightnessDetail(data.sky) ? <Text style={st.sky} testID={`${testID}-sky`}>{skyBrightnessDetail(data.sky)}</Text> : null}
                {data.is_host ? <Text style={[st.tag, st.tagHost]}>HOST</Text> : null}
                {you ? <Text style={[st.tag, st.tagYou]}>YOU</Text> : null}
              </View>
              <Text style={st.cam} numberOfLines={1}>{rig?.camera || "No rig yet"}</Text>
              {rig ? <Text style={st.scope} numberOfLines={1}>{scopeDetail(rig) || rig.telescope}</Text> : null}
              <View style={st.badges}>
                {badges.map((b) => <Text key={b.label} style={[st.badge, b.tone === "ok" ? st.ok : b.tone === "warn" ? st.warn : st.muted]} testID={`${testID}-badge`}>{b.tone === "warn" ? "⚠ " : ""}{b.label}</Text>)}
              </View>
            </View>
          </View>
          {rig ? (
            <>
              <Text style={st.label}>RIG · {(rig.name || "").toUpperCase()}</Text>
              <View style={st.table}>
                {rows.map(([k, v, accent], i) => (
                  <View key={k} style={[st.tr, i === rows.length - 1 && { borderBottomWidth: 0 }]}>
                    <Text style={st.tk}>{k}</Text>
                    <Text style={[st.tv, accent && { color: colors.acc }]} numberOfLines={1}>{v}</Text>
                  </View>
                ))}
              </View>
            </>
          ) : <Text style={st.scope}>{you ? "Add your rig so your subs get your image scale and the party sees your gear." : "No rig details yet."}</Text>}
          {p ? (
            <>
              <Text style={st.label}>IN THIS PARTY</Text>
              <View style={{ flexDirection: "row", gap: 8 }}>
                <Stat k="Subs" v={String(p.subs ?? 0)} />
                <Stat k="Minutes" v={String(Math.round(p.minutes ?? 0))} />
                <Stat k="Points" v={p.points == null ? "—" : String(Math.round(p.points))} accent />
              </View>
            </>
          ) : null}
          {you && onEdit ? (
            <Pressable style={st.edit} onPress={onEdit} accessibilityRole="button" testID={`${testID}-edit`}>
              <Icon name="pencil" size={18} color={colors.priInk} />
              <Text style={st.editText}>Edit my rig</Text>
            </Pressable>
          ) : null}
        </ScrollView>
      </View>
    </Modal>
  );
}

function Stat({ k, v, accent }: { k: string; v: string; accent?: boolean }) {
  return (
    <View style={st.stat}>
      <Text style={st.statK}>{k}</Text>
      <Text style={[st.statV, accent && { color: colors.pri }]}>{v}</Text>
    </View>
  );
}

const st = themedSheet(() => ({
  scrim: { position: "absolute", left: 0, right: 0, top: 0, bottom: 0, backgroundColor: colors.backdrop },
  sheet: { position: "absolute", left: 0, right: 0, bottom: 0, maxHeight: "86%", backgroundColor: colors.sheet, borderTopLeftRadius: 22, borderTopRightRadius: 22, borderWidth: 1, borderColor: colors.hair, paddingTop: 8 },
  grab: { alignSelf: "center", width: 36, height: 5, borderRadius: 3, backgroundColor: colors.line2 },
  done: { alignSelf: "flex-end", paddingHorizontal: 16, paddingVertical: 6 },
  doneText: { color: colors.acc, fontFamily: font.sb, fontSize: 17 },
  head: { flexDirection: "row", alignItems: "center", gap: 14, marginBottom: 6 },
  name: { color: colors.ink, fontFamily: font.b, fontSize: 22, flexShrink: 1 },
  tag: { fontFamily: font.b, fontSize: 11, letterSpacing: 0.8, paddingHorizontal: 6, paddingVertical: 1, borderRadius: 5, borderWidth: 1, overflow: "hidden" },
  tagHost: { color: colors.pri, borderColor: "rgba(100,77,196,0.6)" },
  tagYou: { color: colors.acc, borderColor: "rgba(61,130,115,0.6)" },
  cam: { color: colors.ink, fontFamily: font.sb, fontSize: 16 },
  sky: { color: colors.ink2, fontFamily: font.m, fontSize: 13 },
  scope: { color: colors.ink2, fontFamily: font.r, fontSize: 14 },
  badges: { flexDirection: "row", gap: 6, marginTop: 4, flexWrap: "wrap" },
  badge: { fontFamily: font.b, fontSize: 12, paddingHorizontal: 8, paddingVertical: 3, borderRadius: 7, overflow: "hidden" },
  ok: { color: colors.acc, backgroundColor: colors.accBg },
  warn: { color: colors.warn, backgroundColor: colors.warnBg },
  muted: { color: colors.ink3, backgroundColor: colors.surf2 },
  label: { color: colors.ink3, fontFamily: font.b, fontSize: 11.5, letterSpacing: 1.15, marginTop: 14, marginBottom: 6 },
  table: { borderRadius: 16, borderWidth: 1, borderColor: colors.line, backgroundColor: colors.glass2 },
  tr: { flexDirection: "row", justifyContent: "space-between", alignItems: "center", paddingHorizontal: 14, minHeight: 40, borderBottomWidth: 1, borderBottomColor: colors.line },
  tk: { color: colors.ink2, fontFamily: font.r, fontSize: 14 },
  tv: { color: colors.ink, fontFamily: font.sb, fontSize: 14, flexShrink: 1, marginLeft: 12, textAlign: "right" },
  stat: { flex: 1, borderRadius: 14, borderWidth: 1, borderColor: colors.line, backgroundColor: colors.glass2, padding: 10 },
  statK: { color: colors.ink2, fontFamily: font.r, fontSize: 13 },
  statV: { color: colors.ink, fontFamily: font.b, fontSize: 20, marginTop: 2 },
  edit: { marginTop: 16, height: 56, borderRadius: 28, backgroundColor: colors.pri, flexDirection: "row", alignItems: "center", justifyContent: "center", gap: 8 },
  editText: { color: colors.priInk, fontFamily: font.b, fontSize: 17 },
}));
