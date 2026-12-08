// Header avatar (SPEC 1.2): 36 pt in a 44x44 hit target, 2 pt bg gap + 1.5 pt teal ring. VoiceOver "Your rig
// profile". Tap -> My rig sheet (10). No rig photo -> the badge for your display name (09).
import { useFocusEffect, useRouter } from "expo-router";
import { useCallback, useState } from "react";
import { Pressable } from "react-native";
import { api } from "./api";
import { RigAvatar } from "./RigAvatar";
import { RigSheet, type RigSheetData } from "./RigSheet";
import { colors } from "./theme";

export type MeAvatar = { id: number; display_name: string; avatar: (NonNullable<RigSheetData["rig"]> & { rig_id: number }) | null };

export function HeaderAvatar({ partyId, testID = "header-avatar" }: { partyId?: number | string | null; testID?: string }) {
  const router = useRouter();
  const [me, setMe] = useState<MeAvatar | null>(null);
  const [sheet, setSheet] = useState<RigSheetData | null>(null);
  useFocusEffect(useCallback(() => {
    let live = true;
    api("/api/me").then((m) => { if (live && m?.user) setMe({ id: m.user.id, display_name: m.user.display_name || "You", avatar: m.avatar ?? null }); }).catch(() => {});
    return () => { live = false; };
  }, []));
  if (!me) return null;
  async function open() {
    let data: RigSheetData = { id: me!.id, display_name: me!.display_name, rig: me!.avatar, is_you: true };
    if (partyId) {
      try { data = { ...(await api(`/api/parties/${partyId}/members/${me!.id}/rig`)), is_you: true }; } catch { /* not in a party: gear only */ }
    }
    setSheet(data);
  }
  return (
    <>
      <Pressable onPress={open} hitSlop={{ left: 4, right: 4, top: 0, bottom: 0 }} style={{ width: 44, height: 44, alignItems: "center", justifyContent: "center" }}
        accessibilityRole="button" accessibilityLabel="Your rig profile" testID={testID}>
        <RigAvatar name={me.display_name} photo={me.avatar?.photo} blurhash={me.avatar?.blurhash} size={36} ring={colors.acc} ringGap={2}
          rig={me.avatar} slot="header_36" />
      </Pressable>
      <RigSheet data={sheet} onClose={() => setSheet(null)} testID="my-rig-sheet"
        onEdit={() => { const id = me.avatar?.rig_id; setSheet(null); router.push(id ? { pathname: "/profile/rig", params: { id: String(id) } } : "/profile/rig"); }} />
    </>
  );
}
