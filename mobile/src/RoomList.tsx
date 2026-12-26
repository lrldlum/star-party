// Tools sheet "In this room" (07) and Library member rows: avatar · name · HOST / YOU · camera · scope · the flats
// badge (only a missing flat warns, CDS). First 5, then "Show all N". Tap -> the member rig sheet (02).
import { useState } from "react";
import { Pressable, StyleSheet, Text, View } from "react-native";
import { api } from "./api";
import { gearLine, type AvatarMember } from "./avatar";
import { BortleChip } from "./BortleChip";
import { skyBrightnessLabel } from "./skyBrightness";
import { calibrationBadges } from "./calibrationStatus";
import { RigAvatar } from "./RigAvatar";
import { RigSheet, type RigSheetData } from "./RigSheet";
import { colors, font } from "./theme";

export function RoomList({ members, partyId, meId, limit = 5, testID = "room-list" }: {
  members: AvatarMember[]; partyId: number | string; meId?: number | null; limit?: number; testID?: string;
}) {
  const [all, setAll] = useState(false);
  const [sheet, setSheet] = useState<RigSheetData | null>(null);
  const shown = all ? members : members.slice(0, limit);
  async function open(m: AvatarMember) {
    setSheet({ ...m, is_you: m.id === meId });
    try { setSheet(await api(`/api/parties/${partyId}/members/${m.id}/rig`)); } catch { /* keep the list's data */ }
  }
  return (
    <View testID={testID}>
      <Text style={st.label}>IN THIS ROOM · {members.length}</Text>
      <View style={st.box}>
        {shown.map((m, i) => {
          const badge = calibrationBadges(m.calibration)[0];
          return (
            <Pressable key={m.id} onPress={() => open(m)} style={[st.row, i === shown.length - 1 && members.length <= limit && { borderBottomWidth: 0 }]}
              accessibilityRole="button" accessibilityLabel={`${m.display_name}, ${gearLine(m.rig)}, ${badge.label}`} testID={`${testID}-row-${m.id}`}>
              <RigAvatar name={m.display_name} photo={m.rig?.photo} blurhash={m.rig?.blurhash} size={32} />
              <View style={{ flex: 1, minWidth: 0 }}>
                <View style={{ flexDirection: "row", alignItems: "center", gap: 6 }}>
                  <Text style={st.name} numberOfLines={1}>{m.display_name}</Text>
                  <BortleChip bortle={m.bortle?.bortle} source={m.bortle?.source} size="sm" testID={`${testID}-bortle-${m.id}`} />
                  {skyBrightnessLabel(m.sky) ? <Text style={st.sky} testID={`${testID}-sky-${m.id}`}>{skyBrightnessLabel(m.sky)}</Text> : null}
                  {m.is_host ? <Text style={[st.tag, st.host]} numberOfLines={1}>HOST</Text> : null}
                  {m.id === meId ? <Text style={[st.tag, st.you]} numberOfLines={1}>YOU</Text> : null}
                </View>
                <Text style={st.gear} numberOfLines={1}>{gearLine(m.rig)}</Text>
              </View>
              <Text style={[st.badge, badge.tone === "ok" ? st.ok : badge.tone === "warn" ? st.warn : st.muted]}>{badge.tone === "warn" ? "⚠ " : ""}{badge.label}</Text>
            </Pressable>
          );
        })}
        {members.length > limit ? (
          <Pressable onPress={() => setAll((a) => !a)} style={st.more} accessibilityRole="button" testID={`${testID}-all`}>
            <Text style={st.moreText}>{all ? "Show fewer" : `Show all ${members.length}`}</Text>
          </Pressable>
        ) : null}
      </View>
      <RigSheet data={sheet} onClose={() => setSheet(null)} testID="member-rig-sheet" />
    </View>
  );
}

const st = StyleSheet.create({
  label: { color: "#C5D0DE", fontFamily: font.b, fontSize: 12, letterSpacing: 1.15, marginBottom: 6 },
  box: { borderRadius: 16, borderWidth: 1, borderColor: colors.line, backgroundColor: colors.glass2, overflow: "hidden" },
  row: { flexDirection: "row", alignItems: "center", gap: 12, paddingHorizontal: 14, minHeight: 56, borderBottomWidth: 1, borderBottomColor: colors.line },
  name: { color: colors.ink, fontFamily: font.b, fontSize: 15, flex: 1, flexShrink: 1, minWidth: 0 },
  gear: { color: colors.ink2, fontFamily: font.r, fontSize: 13 },
  sky: { color: colors.ink2, fontFamily: font.m, fontSize: 11, flexShrink: 0 },
  tag: { fontFamily: font.b, fontSize: 12, letterSpacing: 0.8, paddingHorizontal: 6, paddingVertical: 2, borderRadius: 5, borderWidth: 1, overflow: "hidden", flexShrink: 0 },
  host: { color: "#F2F6FC", borderColor: "rgba(34,211,216,0.7)" },
  you: { color: "#9BE7C4", borderColor: "rgba(155,231,196,0.7)" },
  badge: { fontFamily: font.b, fontSize: 12, paddingHorizontal: 8, paddingVertical: 3, borderRadius: 7, overflow: "hidden" },
  ok: { color: colors.acc, backgroundColor: colors.accBg },
  warn: { color: colors.warn, backgroundColor: colors.warnBg },
  muted: { color: colors.ink3, backgroundColor: colors.surf2 },
  more: { minHeight: 44, alignItems: "center", justifyContent: "center" },
  moreText: { color: colors.acc, fontFamily: font.sb, fontSize: 15 },
});
