import { Platform, Text, TextInput, View } from "react-native";
import { colors, font } from "./theme";

export function SessionScheduleFields({
  start, end, onStart, onEnd, web = false,
}: {
  start: string;
  end: string;
  onStart: (value: string) => void;
  onEnd: (value: string) => void;
  web?: boolean;
}) {
  if (web || Platform.OS === "web") {
    return (
      <div data-testid="session-schedule">
        <label>Start time
          <input type="datetime-local" value={start} onChange={(event) => onStart(event.target.value)} data-testid="session-start" />
        </label>
        <label>End time (optional)
          <input type="datetime-local" value={end} onChange={(event) => onEnd(event.target.value)} data-testid="session-end" />
        </label>
        <p>Leave start blank to open the party immediately. Members can RSVP before a scheduled start.</p>
      </div>
    );
  }
  return (
    <View testID="session-schedule">
      <Text style={styles.label}>Start time</Text>
      <TextInput style={styles.input} value={start} onChangeText={onStart} placeholder="YYYY-MM-DDTHH:MM" placeholderTextColor={colors.ink3} testID="session-start" autoCapitalize="none" />
      <Text style={styles.label}>End time (optional)</Text>
      <TextInput style={styles.input} value={end} onChangeText={onEnd} placeholder="YYYY-MM-DDTHH:MM" placeholderTextColor={colors.ink3} testID="session-end" autoCapitalize="none" />
      <Text style={styles.muted}>Leave start blank to open immediately. Members can RSVP before a scheduled start.</Text>
    </View>
  );
}

const styles = {
  label: { color: colors.ink3, fontFamily: font.b, fontSize: 12, marginTop: 14, marginBottom: 6, letterSpacing: 0.6 },
  input: { backgroundColor: colors.field, color: colors.ink, borderColor: colors.fieldLine, borderWidth: 1, borderRadius: 14, padding: 12, fontFamily: font.r },
  muted: { color: colors.ink3, fontFamily: font.r, fontSize: 13, marginTop: 8 },
} as const;
