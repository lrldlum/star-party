import { Text, View } from "react-native";
import { lastRejectLine, rejectionLabel, rejectionsByMember, type RejectionNotice } from "./rejectReasons";
import { colors, font } from "./theme";

export function RejectedFramesList({
  rows, testID = "rejected-frames",
}: {
  rows: readonly RejectionNotice[] | null | undefined;
  testID?: string;
}) {
  const groups = rejectionsByMember(rows);
  const last = lastRejectLine(rows);
  if (!groups.length) return null;
  return (
    <View testID={testID} style={{ gap: 8 }}>
      {last ? <Text testID="last-reject-reason" style={{ color: colors.err, fontFamily: font.sb, fontSize: 13 }}>{last}</Text> : null}
      {groups.map((group) => (
        <View key={group.name} testID={`rejected-member-${group.name}`} style={{ gap: 4 }}>
          <Text style={{ color: colors.ink, fontFamily: font.b, fontSize: 14 }}>{group.name}</Text>
          {group.items.map((item, index) => (
            <Text key={`${item.file || "frame"}-${index}`} style={{ color: colors.err, fontFamily: font.r, fontSize: 13 }}>
              {item.file ? `${item.file}: ` : ""}{rejectionLabel(item)}
            </Text>
          ))}
        </View>
      ))}
    </View>
  );
}
