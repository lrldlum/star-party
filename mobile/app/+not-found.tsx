import { Link } from "expo-router";
import { Text, View } from "react-native";
import { colors } from "../src/theme";

// Unknown links get a real screen with Back (from the root stack) instead of a dead end.
export default function NotFound() {
  return (
    <View style={{ flex: 1, padding: 24, gap: 12, backgroundColor: colors.bg }}>
      <Text style={{ color: colors.ink, fontSize: 22, fontWeight: "700" }}>That screen doesn't exist</Text>
      <Link href="/" style={{ color: colors.teal, fontSize: 16 }} testID="notfound-home">Go to the start</Link>
    </View>
  );
}
