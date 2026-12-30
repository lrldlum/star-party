import { Text, View } from "react-native";
import { BORTLE_CLASS, BORTLE_RGB, RED_BORDER, RED_FILL, sourceLabel } from "./bortleScale";
import { font } from "./theme";
import { Icon } from "./v5/ui";
import type { IconName } from "./v5/icons";

const HEIGHT = { sm: 17, md: 26, lg: 58 } as const;

function sourceGlyph(source?: string | null): IconName | null {
  if (source === "manual") return "pencil";
  if (source === "sqm") return "gauge";
  return null;
}

/** Pill with the class number. The source, when it is not the location estimate, is a glyph beside it. */
export function BortleChip({ bortle, source, size = "sm", red = false, testID }: {
  bortle?: number | null; source?: string | null; size?: keyof typeof HEIGHT; red?: boolean; testID?: string;
}) {
  if (bortle == null) return null;
  const rgb = BORTLE_RGB[bortle] || "242,245,249";
  const h = HEIGHT[size];
  const solid = red && bortle >= 8;
  const glyph = size === "lg" ? null : sourceGlyph(source);
  const fill = red ? RED_FILL[bortle - 1] : `rgba(${rgb},0.16)`;
  const border = red ? RED_BORDER[bortle - 1] : `rgba(${rgb},0.5)`;
  const ink = solid ? "#000" : red ? "#FF0000" : (BORTLE_CLASS[bortle]?.color || `rgb(${rgb})`);
  return (
    <View testID={testID} accessibilityLabel={`Bortle ${bortle}, ${sourceLabel(source)}`} style={{ flexDirection: "row", alignItems: "center", gap: 4 }}>
      <View style={{ height: h, minWidth: h, paddingHorizontal: size === "lg" ? 8 : 6, borderRadius: size === "lg" ? 17 : size === "md" ? 9 : 6,
        alignItems: "center", justifyContent: "center", backgroundColor: fill, borderWidth: 1, borderColor: border,
        ...(red && bortle >= 9 ? { shadowColor: "#FF0000", shadowOpacity: 1, shadowRadius: 0, shadowOffset: { width: 0, height: 0 } } : {}) }}>
        <Text style={{ color: ink, fontFamily: font.b, fontSize: size === "lg" ? 22 : size === "md" ? 13 : 10 }}>B{bortle}</Text>
      </View>
      {glyph ? <Icon name={glyph} size={size === "md" ? 13 : 11} color={red ? "#FF0000" : "#7F93A7"} /> : null}
    </View>
  );
}
