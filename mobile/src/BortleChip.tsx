import { Text, View } from "react-native";
import { BORTLE_CLASS, sourceLabel } from "./bortleScale";
import { font } from "./theme";

const HEIGHT = { sm: 17, md: 26, lg: 58 } as const;

/** Pill with the class number. Colour is extra; the number is always there. No coordinates. */
export function BortleChip({ bortle, source, size = "sm", red = false, testID }: {
  bortle?: number | null; source?: string | null; size?: keyof typeof HEIGHT; red?: boolean; testID?: string;
}) {
  if (bortle == null) return null;
  const color = red ? "#FF0000" : (BORTLE_CLASS[bortle]?.color || "#F4F7FB");
  const h = HEIGHT[size];
  const solid = red && bortle >= 8;
  return (
    <View testID={testID} accessibilityLabel={`Bortle ${bortle}, ${sourceLabel(source)}`}
      style={{ height: h, minWidth: h, paddingHorizontal: 6, borderRadius: 999, alignItems: "center", justifyContent: "center",
        backgroundColor: solid ? "#FF0000" : red ? "#000" : color + "29", borderWidth: 1, borderColor: solid ? "#FF0000" : red ? "#4D0000" : color + "80" }}>
      <Text style={{ color: solid ? "#000" : red ? "#FF0000" : color, fontFamily: font.b, fontSize: size === "lg" ? 22 : size === "md" ? 12 : 10 }}>B{bortle}</Text>
    </View>
  );
}
