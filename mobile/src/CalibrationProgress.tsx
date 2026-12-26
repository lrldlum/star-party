// Screen 14: the live view's calibration card (4 steps, the bar, Cancel). Steps come from the stack's
// calib_progress events (engine recalibrate / restack) plus the phone's own upload count.
import { Pressable, Text, View } from "react-native";
import { progressSteps, type ApplyTo, type CalEvent, type CalKind } from "./partyFeatures";
import { colors, font } from "./theme";
import { Icon } from "./v5/ui";
import { themedSheet } from "./themedStyles";

export function CalibrationProgress({ kind, uploaded, total, mb, filter, events, version, applyTo, count, onCancel, testID = "cal-progress" }: {
  kind: CalKind; uploaded: number; total: number; mb?: number; filter?: string | null; events: CalEvent[]; version?: number | null; applyTo: ApplyTo; count?: number;
  onCancel?: () => void; testID?: string;
}) {
  const p = progressSteps({ kind, uploaded, total, mb, filter, events, version, applyTo, count });
  const [lead, ...rest] = p.headline.split(" · ");
  return (
    <View style={st.card} testID={testID}>
      <View style={st.top}>
        <View style={st.ico}><Icon name="layers" size={16} color={colors.pri} /></View>
        <View style={{ flex: 1, minWidth: 0 }}>
          <Text style={st.title} numberOfLines={1}>{lead}{rest.length ? <Text style={{ color: colors.pri }}> · {rest.join(" · ")}</Text> : null}</Text>
          <Text style={st.sub}>{Math.min(uploaded, total)} of {total} uploaded · {p.step}</Text>
        </View>
        <View style={st.chev}><Icon name="chevu" size={14} color={colors.ink2} /></View>
      </View>
      <View style={st.bar}><View style={[st.fill, { width: `${Math.max(4, p.pct)}%` }]} /></View>
      <View style={{ paddingHorizontal: 14, paddingTop: 8 }}>
        {p.steps.map((s, i) => (
          <View key={i} style={st.step} testID={`cal-step-${s.state}`}>
            <View style={{ alignItems: "center", width: 22 }}>
              <View style={[st.dot, s.state === "done" && st.dotDone, s.state === "active" && st.dotActive]}>
                {s.state === "done" ? <Icon name="check" size={12} color="#0B1520" /> : null}
              </View>
              {i < p.steps.length - 1 ? <View style={[st.rail, s.state === "done" && { backgroundColor: colors.acc }]} /> : null}
            </View>
            <View style={{ flex: 1, paddingBottom: 10 }}>
              <Text style={[st.stepTitle, s.state === "todo" && { color: colors.ink3 }]}>{s.title}</Text>
              {s.sub ? <Text style={st.stepSub}>{s.sub}</Text> : null}
            </View>
          </View>
        ))}
        <View style={st.foot}>
          <Text style={st.footText}>Your subs stay in the stack while this runs.</Text>
          {onCancel && !p.done ? (
            <Pressable onPress={onCancel} style={st.cancel} accessibilityRole="button" testID={`${testID}-cancel`}>
              <Icon name="x" size={13} color={colors.ink2} /><Text style={st.cancelText}>Cancel</Text>
            </Pressable>
          ) : null}
        </View>
      </View>
    </View>
  );
}

const st = themedSheet(() => ({
  card: { backgroundColor: colors.surf, borderBottomWidth: 1, borderBottomColor: colors.line, paddingBottom: 10 },
  top: { flexDirection: "row", alignItems: "center", gap: 10, paddingHorizontal: 14, paddingTop: 10, paddingBottom: 8 },
  ico: { width: 30, height: 30, borderRadius: 9, backgroundColor: "rgba(100,77,196,0.14)", alignItems: "center", justifyContent: "center" },
  title: { color: colors.ink, fontFamily: font.b, fontSize: 14.5 },
  sub: { color: colors.ink3, fontFamily: font.r, fontSize: 12 },
  chev: { width: 30, height: 30, borderRadius: 15, borderWidth: 1, borderColor: colors.line2, alignItems: "center", justifyContent: "center" },
  bar: { height: 3, backgroundColor: colors.track },
  fill: { height: 3, backgroundColor: colors.pri },
  step: { flexDirection: "row", gap: 10 },
  dot: { width: 20, height: 20, borderRadius: 10, borderWidth: 2, borderColor: colors.line2, alignItems: "center", justifyContent: "center" },
  dotDone: { backgroundColor: colors.acc, borderColor: colors.acc },
  dotActive: { borderColor: colors.pri, borderRightColor: "transparent" },
  rail: { width: 2, flex: 1, minHeight: 12, backgroundColor: colors.line2 },
  stepTitle: { color: colors.ink, fontFamily: font.sb, fontSize: 14 },
  stepSub: { color: colors.ink3, fontFamily: font.r, fontSize: 12 },
  foot: { flexDirection: "row", alignItems: "center", justifyContent: "space-between", marginTop: 2 },
  footText: { color: colors.ink3, fontFamily: font.r, fontSize: 12, flex: 1 },
  cancel: { flexDirection: "row", alignItems: "center", gap: 5, height: 30, paddingHorizontal: 12, borderRadius: 15, borderWidth: 1, borderColor: colors.line2 },
  cancelText: { color: colors.ink2, fontFamily: font.sb, fontSize: 13 },
}));
