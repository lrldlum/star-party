// Party card member row (SPEC 1.2): 32 pt avatars overlapping -10 with a 2 pt card-base ring, max 4 + a "+N" disc,
// host amber dot; then "7 rigs shooting now" (or the first names). Its own line under the meta.
import { Pressable, Text, View } from "react-native";
import { avatarStack, memberRowText, type AvatarMember } from "./avatar";
import { RigAvatar } from "./RigAvatar";
import { colors, font } from "./theme";
import { themedSheet } from "./themedStyles";

const RING = "#101827";

export function AvatarStack<M extends AvatarMember>({ members, size = 32, overlap = 10, max = 4, onMember, testID = "member-row" }: {
  members: M[]; size?: number; overlap?: number; max?: number; onMember?: (m: M) => void; testID?: string;
}) {
  const { shown, extra } = avatarStack(members, max);
  const text = memberRowText(members);
  if (!members.length) return null;
  return (
    <View style={st.row} testID={testID}>
      <View style={{ flexDirection: "row" }}>
        {shown.map((m, i) => (
          <Pressable key={m.id} onPress={onMember ? () => onMember(m) : undefined} disabled={!onMember} hitSlop={4}
            accessibilityRole={onMember ? "button" : undefined} accessibilityLabel={`${m.display_name}'s rig`}
            style={[st.slot, { width: size + 4, height: size + 4, borderRadius: (size + 4) / 2, marginLeft: i ? -overlap : 0, zIndex: 10 - i }]}>
            <RigAvatar name={m.display_name} photo={m.rig?.photo} blurhash={m.rig?.blurhash} size={size} hostDot={!!m.is_host} testID={`${testID}-av-${m.id}`} />
          </Pressable>
        ))}
        {extra ? (
          <View style={[st.slot, st.more, { width: size + 4, height: size + 4, borderRadius: (size + 4) / 2, marginLeft: -overlap }]} testID={`${testID}-more`}>
            <Text style={st.moreText}>+{extra}</Text>
          </View>
        ) : null}
      </View>
      <Text style={st.text} numberOfLines={1} accessibilityLabel={`${text.bold}${text.rest}`}><Text style={st.bold}>{text.bold}</Text>{text.rest}</Text>
    </View>
  );
}

const st = themedSheet(() => ({
  row: { flexDirection: "row", alignItems: "center", gap: 10, marginTop: 8 },
  slot: { backgroundColor: RING, alignItems: "center", justifyContent: "center" },
  more: { backgroundColor: colors.surf3, borderWidth: 2, borderColor: RING },
  moreText: { color: colors.ink, fontFamily: font.b, fontSize: 12 },
  text: { color: colors.ink2, fontFamily: font.r, fontSize: 14, flexShrink: 1 },
  bold: { color: colors.ink, fontFamily: font.b },
}));
