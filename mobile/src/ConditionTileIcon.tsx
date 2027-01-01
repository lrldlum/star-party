import { View } from "react-native";
import type { CloudIconKind } from "./skyTileConfig";
import type { MoonPhaseName } from "./skyForecastMath";

export function CloudCoverIcon({ kind, color }: { kind: CloudIconKind; color: string }) {
  if (kind === "starry") {
    return (
      <View style={{ width: 16, height: 14, alignItems: "center", justifyContent: "center" }}>
        <View style={{ width: 3, height: 3, borderRadius: 2, backgroundColor: color, position: "absolute", left: 2, top: 2 }} />
        <View style={{ width: 2, height: 2, borderRadius: 1, backgroundColor: color, position: "absolute", right: 3, top: 4 }} />
        <View style={{ width: 2.5, height: 2.5, borderRadius: 2, backgroundColor: color, position: "absolute", left: 7, bottom: 2 }} />
      </View>
    );
  }
  const puff = kind === "overcast" ? 14 : kind === "partly" ? 12 : 10;
  return (
    <View style={{ width: 16, height: 14, justifyContent: "flex-end" }}>
      {kind !== "few" ? <View style={{ position: "absolute", left: 1, top: 1, width: 3, height: 3, borderRadius: 2, backgroundColor: color, opacity: 0.7 }} /> : null}
      <View style={{ width: puff, height: 7, borderRadius: 6, backgroundColor: color, alignSelf: "center" }} />
      {kind === "overcast" ? <View style={{ width: 16, height: 5, borderRadius: 4, backgroundColor: color, marginTop: -2 }} /> : null}
    </View>
  );
}

export function MoonPhaseIcon({ phase, color }: { phase: MoonPhaseName; color: string }) {
  const waxing = phase === "waxing-crescent" || phase === "first-quarter" || phase === "waxing-gibbous" || phase === "new";
  const cover =
    phase === "new" ? 1
      : phase === "waxing-crescent" || phase === "waning-crescent" ? 0.72
        : phase === "first-quarter" || phase === "last-quarter" ? 0.5
          : phase === "waxing-gibbous" || phase === "waning-gibbous" ? 0.22
            : 0;
  return (
    <View style={{ width: 14, height: 14, borderRadius: 7, borderWidth: 1.4, borderColor: color, overflow: "hidden", backgroundColor: phase === "new" ? "transparent" : color }}>
      {cover > 0 && phase !== "full" ? (
        <View style={{ position: "absolute", top: 0, bottom: 0, width: `${Math.round(cover * 100)}%`, backgroundColor: "transparent", borderColor: color, ...(waxing ? { left: 0, backgroundColor: "rgba(0,0,0,0.0)" } : { right: 0 }) }} />
      ) : null}
      {cover > 0 && phase !== "new" && phase !== "full" ? (
        <View style={{ position: "absolute", top: -1, bottom: -1, width: `${Math.round(cover * 100)}%`, ...(waxing ? { left: 0 } : { right: 0 }) }}>
          <View style={{ flex: 1, backgroundColor: "rgba(15,23,42,0.55)" }} />
        </View>
      ) : null}
    </View>
  );
}

export function SeeingIcon({ color }: { color: string }) {
  return (
    <View style={{ width: 16, height: 12, justifyContent: "center", gap: 2 }}>
      <View style={{ height: 1.6, borderRadius: 1, backgroundColor: color, width: 14 }} />
      <View style={{ height: 1.6, borderRadius: 1, backgroundColor: color, width: 10, marginLeft: 3 }} />
      <View style={{ height: 1.6, borderRadius: 1, backgroundColor: color, width: 13 }} />
    </View>
  );
}

export function TransparencyIcon({ color }: { color: string }) {
  return <View style={{ width: 12, height: 12, borderRadius: 6, borderWidth: 1.6, borderColor: color, backgroundColor: `${color}33` }} />;
}

export function BortleIcon({ color }: { color: string }) {
  return (
    <View style={{ width: 12, height: 14, justifyContent: "flex-end", gap: 1 }}>
      <View style={{ height: 3, backgroundColor: color, opacity: 0.45 }} />
      <View style={{ height: 3, backgroundColor: color, opacity: 0.7 }} />
      <View style={{ height: 3, backgroundColor: color }} />
    </View>
  );
}
