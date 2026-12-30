// Tools sheet "In this room" (07) and Library member rows: avatar · name · HOST / YOU · camera · scope · the flats
// badge (only a missing flat warns, CDS). First 5, then "Show all N". Tap -> the member rig sheet (02).
import { useState } from "react";
import { Pressable, Text, View } from "react-native";
import { api } from "./api";
import { gearLine, type AvatarMember } from "./avatar";
import { BortleChip } from "./BortleChip";
import { skyBrightnessLabel } from "./skyBrightness";
import { calibrationBadges } from "./calibrationStatus";
import { RigAvatar } from "./RigAvatar";
import { RigSheet, type RigSheetData } from "./RigSheet";
import { canDemote, canPromote, demoteBody, promoteBody, roleBadge } from "./cohost";
import { colors, font } from "./theme";
import { themedSheet } from "./themedStyles";

export function RoomList({ members, partyId, meId, limit = 5, testID = "room-list", isHost = false, onRoleChanged }: {
  members: AvatarMember[]; partyId: number | string; meId?: number | null; limit?: number; testID?: string;
  isHost?: boolean; onRoleChanged?: () => void;
}) {
  const [all, setAll] = useState(false);
  const [sheet, setSheet] = useState<RigSheetData | null>(null);
  const shown = all ? members : members.slice(0, limit);
  async function open(m: AvatarMember) {
    setSheet({ ...m, is_you: m.id === meId });
    try { setSheet(await api(`/api/parties/${partyId}/members/${m.id}/rig`)); } catch { /* keep the list's data */ }
  }
  async function setRole(m: AvatarMember, role: "co-host" | "contributor") {
    try {
      await api(`/api/parties/${partyId}/members/${m.id}/role`, { method: "POST", body: JSON.stringify(role === "co-host" ? promoteBody() : demoteBody()) });
      onRoleChanged?.();
    } catch { /* the list stays as it was */ }
  }
  return (
    <View testID={testID}>
      <Text style={st.label}>IN THIS ROOM · {members.length}</Text>
      <View style={st.box}>
        {shown.map((m, i) => {
          const badge = calibrationBadges(m.calibration)[0];
          const role = roleBadge(m);
          return (
            <View key={m.id} style={[st.row, i === shown.length - 1 && members.length <= limit && { borderBottomWidth: 0 }]} testID={`${testID}-row-${m.id}`}>
            <Pressable onPress={() => open(m)} style={{ flex: 1, minWidth: 0 }}
              accessibilityRole="button" accessibilityLabel={`${m.display_name}, ${gearLine(m.rig)}, ${badge.label}`}>
              <View style={{ flexDirection: "row", alignItems: "center", gap: 12 }}>
              <RigAvatar name={m.display_name} photo={m.rig?.photo} blurhash={m.rig?.blurhash} size={32} />
              <View style={{ flex: 1, minWidth: 0 }}>
                <View style={{ flexDirection: "row", alignItems: "center", gap: 6, flexWrap: "wrap" }}>
                  <Text style={st.name} numberOfLines={1}>{m.display_name}</Text>
                  <BortleChip bortle={m.bortle?.bortle} source={m.bortle?.source} size="sm" testID={`${testID}-bortle-${m.id}`} />
                  {skyBrightnessLabel(m.sky) ? <Text style={st.sky} testID={`${testID}-sky-${m.id}`}>{skyBrightnessLabel(m.sky)}</Text> : null}
                  {role === "HOST" ? <Text style={[st.tag, st.host]} numberOfLines={1}>HOST</Text> : null}
                  {role === "CO-HOST" ? <Text style={[st.tag, st.cohost]} numberOfLines={1} testID={`${testID}-cohost-${m.id}`}>CO-HOST</Text> : null}
                  {m.id === meId ? <Text style={[st.tag, st.you]} numberOfLines={1}>YOU</Text> : null}
                </View>
                <Text style={st.gear} numberOfLines={1}>{gearLine(m.rig)}</Text>
              </View>
              <Text style={[st.badge, badge.tone === "ok" ? st.ok : badge.tone === "warn" ? st.warn : st.muted]}>{badge.tone === "warn" ? "⚠ " : ""}{badge.label}</Text>
              </View>
            </Pressable>
            {canPromote({ is_host: isHost }, m) ? (
              <Pressable onPress={() => void setRole(m, "co-host")} testID={`${testID}-promote-${m.id}`} accessibilityRole="button" accessibilityLabel={`Make ${m.display_name} a co-host`} style={st.roleHit}>
                <Text style={st.roleBtn}>Make co-host</Text>
              </Pressable>
            ) : null}
            {canDemote({ is_host: isHost }, m) ? (
              <Pressable onPress={() => void setRole(m, "contributor")} testID={`${testID}-demote-${m.id}`} accessibilityRole="button" accessibilityLabel={`Remove co-host from ${m.display_name}`} style={st.roleHit}>
                <Text style={st.roleBtn}>Remove co-host</Text>
              </Pressable>
            ) : null}
            </View>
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

const st = themedSheet(() => ({
  label: { color: colors.ink2, fontFamily: font.b, fontSize: 12, letterSpacing: 1.15, marginBottom: 6 },
  box: { borderRadius: 16, borderWidth: 1, borderColor: colors.line, backgroundColor: colors.glass2, overflow: "hidden" },
  row: { paddingHorizontal: 14, paddingVertical: 8, minHeight: 56, borderBottomWidth: 1, borderBottomColor: colors.line },
  name: { color: colors.ink, fontFamily: font.b, fontSize: 15, flexShrink: 1, minWidth: 48 },
  gear: { color: colors.ink2, fontFamily: font.r, fontSize: 13 },
  sky: { color: colors.ink2, fontFamily: font.m, fontSize: 11, flexShrink: 0 },
  tag: { fontFamily: font.b, fontSize: 12, letterSpacing: 0.8, paddingHorizontal: 6, paddingVertical: 2, borderRadius: 5, borderWidth: 1, overflow: "hidden", flexShrink: 0 },
  host: { color: colors.ink, borderColor: "rgba(34,211,216,0.7)" },
  cohost: { color: colors.pri, borderColor: "rgba(242,166,94,0.8)" },
  you: { color: colors.acc, borderColor: "rgba(155,231,196,0.7)" },
  roleBtn: { color: colors.acc, fontFamily: font.b, fontSize: 12 },
  roleHit: { minHeight: 32, justifyContent: "center", paddingLeft: 44, paddingTop: 4 },
  badge: { fontFamily: font.b, fontSize: 12, paddingHorizontal: 8, paddingVertical: 3, borderRadius: 7, overflow: "hidden" },
  ok: { color: colors.acc, backgroundColor: colors.accBg },
  warn: { color: colors.warn, backgroundColor: colors.warnBg },
  muted: { color: colors.ink3, backgroundColor: colors.surf2 },
  more: { minHeight: 44, alignItems: "center", justifyContent: "center" },
  moreText: { color: colors.acc, fontFamily: font.sb, fontSize: 15 },
}));
