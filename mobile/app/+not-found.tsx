import { Link } from "expo-router";
import { Text, View } from "react-native";
import { colors, font } from "../src/theme";
import { withV5 } from "../src/v5/withV5";

// Unknown links get a real screen with Back (from the root stack) instead of a dead end.
function NotFound() {
  return (
    <View style={{ flex: 1, padding: 24, gap: 12, backgroundColor: "transparent" }}>
      <Text style={{ color: colors.ink, fontSize: 22, fontFamily: font.b }}>That screen doesn't exist</Text>
      <Link href="/" style={{ fontFamily: font.r, color: colors.teal, fontSize: 16 }} testID="notfound-home">Go to the start</Link>
    </View>
  );
}

export default withV5(NotFound, { art: "app" });
