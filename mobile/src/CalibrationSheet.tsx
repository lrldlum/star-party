// Live calibration (SPEC §2.1, screens 12-13): step 1 picks the frame type and the source, step 2 says what the
// frames will re-calibrate ("All my subs here · N" / "From now on") with the header checks the server ran
// (POST /api/stacks/{id}/calibration/plan). Subs whose raw frame is gone are never offered for re-calibration.
import { useEffect, useState } from "react";
import { ActivityIndicator, Modal, Pressable, ScrollView, Text, View } from "react-native";
import { useSafeAreaInsets } from "react-native-safe-area-context";
import { api } from "./api";
import { applyView, CAL_KINDS, type ApplyTo, type CalKind, type CalPlan } from "./partyFeatures";
import { RigAvatar } from "./RigAvatar";
import { colors, font } from "./theme";
import { Icon, PrimaryButton, useBottomPad } from "./v5/ui";
import { themedSheet } from "./themedStyles";
import { LANDSCAPE_MODAL_ORIENTATIONS } from "./modalOrientations";

export type CalSource = "asiair" | "files" | "watch";
export type CalStart = { kind: CalKind; source: CalSource; applyTo: ApplyTo; frames: number; matches: number };

export function CalibrationSheet({ visible, onClose, stackId, rig, found, onStart, initialStep = 1, initialKind = "flat", testID = "cal-sheet" }: {
  visible: boolean; onClose: () => void; stackId: string | null; rig: { name: string; line: string; photo?: any } | null;
  found: Partial<Record<CalKind, { count: number; exposure?: number; filter?: string | null; headers?: string[] }>>;
  onStart: (s: CalStart) => void; initialStep?: 1 | 2; initialKind?: CalKind; testID?: string;
}) {
  const ins = useSafeAreaInsets();
  const bpad = useBottomPad();
  const [step, setStep] = useState<1 | 2>(initialStep);
  const [kind, setKind] = useState<CalKind>(initialKind);
  const [source, setSource] = useState<CalSource>("asiair");
  const [applyTo, setApplyTo] = useState<ApplyTo>("existing");
  const [plan, setPlan] = useState<CalPlan | null>(null);
  const [err, setErr] = useState("");
  const [seeSubs, setSeeSubs] = useState<string | null>(null);
  const [wantFilter, setWantFilter] = useState<string | null>(null);
  const f = found[kind];
  const frames = f?.count || plan?.frames || 0;

  useEffect(() => { if (visible) { setStep(initialStep); setKind(initialKind); } }, [visible, initialStep, initialKind]);
  useEffect(() => {
    if (!visible || step !== 2 || !stackId) return;
    setPlan(null); setErr("");
    api(`/api/stacks/${stackId}/calibration/plan`, { method: "POST", body: JSON.stringify({ kind, rig: "asiair", headers: f?.headers ?? [] }) })
      .then((p) => setPlan(p)).catch((e) => setErr(e instanceof Error ? e.message : "Could not check your subs."));
  }, [visible, step, stackId, kind]);

  const v = applyView(plan, applyTo, frames, f?.filter ?? null);
  const kindTitle = CAL_KINDS.find((x) => x.kind === kind)!.title.toLowerCase();
  const rigHead = rig ? (
    <View style={st.rigRow}>
      <RigAvatar name={rig.name} photo={rig.photo} size={22} />
      <Text style={st.rigText} numberOfLines={1}>{rig.name} · {rig.line}</Text>
    </View>
  ) : null;

  return (
    <Modal visible={visible} transparent animationType="slide" onRequestClose={onClose} supportedOrientations={[...LANDSCAPE_MODAL_ORIENTATIONS]}>
      <Pressable style={st.scrim} onPress={onClose} />
      <View style={[st.sheet, { paddingBottom: bpad }]} testID={testID}>
        <View style={st.grab} />
        <View style={st.head}>
          <Text style={st.kicker}>STEP {step} OF 2</Text>
          <Pressable onPress={onClose} hitSlop={10} accessibilityRole="button" testID={`${testID}-cancel`}><Text style={st.cancel}>Cancel</Text></Pressable>
        </View>
        <ScrollView contentContainerStyle={{ paddingHorizontal: 16, paddingBottom: 8 }}>
          {step === 1 ? (
            <View testID="cal-step-1">
              <Text style={st.h1}>Add calibration</Text>
              {rigHead}
              <Text style={st.label}>FRAME TYPE</Text>
              <View style={st.grid}>
                {CAL_KINDS.map((k) => {
                  const on = k.kind === kind;
                  return (
                    <Pressable key={k.kind} onPress={() => setKind(k.kind)} style={[st.kind, on && st.kindOn]} accessibilityRole="radio" accessibilityState={{ checked: on }} testID={`cal-kind-${k.kind}`}>
                      <View style={{ flexDirection: "row", alignItems: "center", gap: 8 }}>
                        <Icon name={k.kind === "flat" ? "layers" : k.kind === "bias" ? "pinch" : k.kind === "dark" ? "eye" : "tabs"} size={15} color={on ? colors.acc : colors.ink} />
                        <Text style={[st.kindTitle, on && { color: colors.acc }]}>{k.title}</Text>
                        {on ? <Icon name="check" size={15} color={colors.acc} style={{ marginLeft: "auto" }} /> : null}
                      </View>
                      <Text style={st.kindDesc}>{k.desc}</Text>
                      <Text style={st.kindSug}>{k.suggested}</Text>
                    </Pressable>
                  );
                })}
              </View>
              <Text style={st.label}>FROM</Text>
              <View style={st.table}>
                {([
                  ["asiair", "camera", `ASIAIR · ${CAL_KINDS.find((x) => x.kind === kind)!.title.replace(/s$/, "")} folder`, frames ? `Found ${frames} new ${kindTitle}${f?.exposure ? ` · ${f.exposure} s` : ""}${f?.filter ? ` · ${f.filter}` : ""}` : `We'll look for new ${wantFilter ? `${wantFilter} ` : ""}${kindTitle} when you tap Next`],
                  ["files", "upload", "Files", "FITS or XISF from the Files app"],
                  ["watch", "eye", `Watch ASIAIR for new ${CAL_KINDS.find((x) => x.kind === kind)!.title.toLowerCase()}`, "Send each one as soon as it is saved"],
                ] as const).map(([key, icon, title, sub], i) => (
                  <Pressable key={key} onPress={() => setSource(key)} style={[st.src, i < 2 && st.sep]} accessibilityRole="radio" accessibilityState={{ checked: source === key }} testID={`cal-src-${key}`}>
                    <View style={st.srcIcon}><Icon name={icon} size={16} color={colors.ink} /></View>
                    <View style={{ flex: 1, minWidth: 0 }}>
                      <Text style={st.srcTitle}>{title}</Text>
                      <Text style={st.srcSub} numberOfLines={1}>{sub}</Text>
                    </View>
                    <View style={[st.radio, source === key && st.radioOn]}>{source === key ? <View style={st.radioDot} /> : null}</View>
                  </Pressable>
                ))}
              </View>
              <PrimaryButton title="Next · choose subs" onPress={() => setStep(2)} style={{ marginTop: 16 }} testID="cal-next" />
            </View>
          ) : (
            <View testID="cal-step-2">
              <Text style={st.h1}>{v.title}</Text>
              {rigHead}
              <View style={st.seg}>
                <Pressable style={[st.segBtn, v.applyTo === "existing" && st.segOn]} disabled={!v.canExisting} onPress={() => setApplyTo("existing")} testID="cal-apply-existing" accessibilityState={{ selected: v.applyTo === "existing", disabled: !v.canExisting }}>
                  <Text style={[st.segText, v.applyTo === "existing" && st.segTextOn, !v.canExisting && { color: colors.ink3 }]}>{v.allLabel}</Text>
                </Pressable>
                <Pressable style={[st.segBtn, v.applyTo === "future" && st.segOn]} onPress={() => setApplyTo("future")} testID="cal-apply-future">
                  <Text style={[st.segText, v.applyTo === "future" && st.segTextOn]}>From now on</Text>
                </Pressable>
              </View>
              {!plan && !err ? <ActivityIndicator color={colors.acc} style={{ marginTop: 20 }} /> : null}
              {err ? <Text style={[st.srcSub, { color: colors.err, marginTop: 12 }]}>{err}</Text> : null}
              {plan ? (
                <>
                  {plan.checks.length ? (
                    <View style={[st.table, { marginTop: 14 }]} testID="cal-checks">
                      <Text style={st.checkLead}>{kind === "flat" ? "Flats" : CAL_KINDS.find((x) => x.kind === kind)!.title} must match your subs on these. We checked the FITS headers:</Text>
                      {[{ field: "Rig", ok: true, detail: rig?.name ?? "" }, ...plan.checks].map((c) => (
                        <View key={c.field} style={st.check}>
                          <Icon name={c.ok ? "check" : "alertc"} size={15} color={c.ok ? colors.acc : colors.warn} />
                          <Text style={st.checkK}>{c.field}</Text>
                          <Text style={[st.checkV, !c.ok && { color: colors.warn }]} numberOfLines={1}>{c.detail}</Text>
                        </View>
                      ))}
                    </View>
                  ) : null}
                  {v.banners.map((b) => (
                    <View key={b.title} style={st.warnCard} testID="cal-skip-banner">
                      <View style={{ flexDirection: "row", gap: 8, alignItems: "center" }}><Icon name="alertc" size={16} color={colors.warn} /><Text style={st.warnTitle}>{b.title}</Text></View>
                      <Text style={st.warnBody}>{b.body}</Text>
                      {b.actions.length ? (
                        <View style={st.warnActions}>
                          {b.actions.map((a) => (
                            <Pressable key={a.key} style={[st.sbtn, a.key === "add" && st.sbtnAcc]} accessibilityRole="button" testID={`cal-skip-${a.key}`}
                              onPress={() => { if (a.key === "see") setSeeSubs(seeSubs === b.title ? null : b.title); else { setWantFilter(b.filter ?? null); setStep(1); } }}>
                              <Text style={[st.sbtnText, a.key === "add" && { color: colors.acc }]}>{a.label}</Text>
                            </Pressable>
                          ))}
                        </View>
                      ) : null}
                      {seeSubs === b.title ? <Text style={st.warnBody} testID="cal-skip-list">{(plan?.skipped ?? []).filter((x) => b.subs.includes(x.sub)).map((x) => (x.n ? `#${x.n}` : x.sub)).join(" · ")}</Text> : null}
                    </View>
                  ))}
                  {v.rawLine ? <Text style={st.rawLine} testID="cal-raw-line">{v.rawLine}</Text> : null}
                  {v.note ? <Text style={st.note}>{v.note}</Text> : null}
                  <PrimaryButton title={v.cta} onPress={() => onStart({ kind, source, applyTo: v.applyTo, frames, matches: plan.matches })} style={{ marginTop: 14 }} testID="cal-upload" />
                  <Text style={[st.note, { textAlign: "center" }]}>{v.foot}</Text>
                </>
              ) : null}
            </View>
          )}
        </ScrollView>
      </View>
    </Modal>
  );
}

const st = themedSheet(() => ({
  scrim: { position: "absolute", left: 0, right: 0, top: 0, bottom: 0, backgroundColor: colors.backdrop },
  sheet: { position: "absolute", left: 0, right: 0, bottom: 0, maxHeight: "88%", backgroundColor: colors.sheet, borderTopLeftRadius: 22, borderTopRightRadius: 22, borderWidth: 1, borderColor: colors.hair, paddingTop: 8 },
  grab: { alignSelf: "center", width: 36, height: 5, borderRadius: 3, backgroundColor: colors.line2 },
  head: { flexDirection: "row", justifyContent: "space-between", alignItems: "center", paddingHorizontal: 16, paddingTop: 10 },
  kicker: { color: colors.acc, fontFamily: font.b, fontSize: 12, letterSpacing: 1.2 },
  cancel: { color: colors.ink2, fontFamily: font.sb, fontSize: 16 },
  h1: { color: colors.ink, fontFamily: font.xb, fontSize: 22, marginTop: 6 },
  rigRow: { flexDirection: "row", alignItems: "center", gap: 8, marginTop: 6 },
  rigText: { color: colors.ink2, fontFamily: font.m, fontSize: 13.5, flexShrink: 1 },
  label: { color: colors.ink3, fontFamily: font.b, fontSize: 11.5, letterSpacing: 1.15, marginTop: 16, marginBottom: 8 },
  grid: { flexDirection: "row", flexWrap: "wrap", gap: 8 },
  kind: { width: "48.6%", borderRadius: 14, borderWidth: 1, borderColor: colors.line, backgroundColor: colors.glass2, padding: 11, gap: 4 },
  kindOn: { borderColor: colors.acc, backgroundColor: "rgba(61,130,115,0.08)" },
  kindTitle: { color: colors.ink, fontFamily: font.b, fontSize: 15 },
  kindDesc: { color: colors.ink2, fontFamily: font.r, fontSize: 12, lineHeight: 16 },
  kindSug: { color: colors.ink3, fontFamily: font.sb, fontSize: 11.5 },
  table: { borderRadius: 16, borderWidth: 1, borderColor: colors.line, backgroundColor: colors.glass2, overflow: "hidden" },
  src: { flexDirection: "row", alignItems: "center", gap: 12, paddingHorizontal: 12, paddingVertical: 11 },
  sep: { borderBottomWidth: 1, borderBottomColor: colors.line },
  srcIcon: { width: 30, height: 30, borderRadius: 9, backgroundColor: colors.surf3, alignItems: "center", justifyContent: "center" },
  srcTitle: { color: colors.ink, fontFamily: font.sb, fontSize: 14.5 },
  srcSub: { color: colors.ink3, fontFamily: font.r, fontSize: 12.5 },
  radio: { width: 20, height: 20, borderRadius: 10, borderWidth: 2, borderColor: colors.line2, alignItems: "center", justifyContent: "center" },
  radioOn: { borderColor: colors.acc },
  radioDot: { width: 10, height: 10, borderRadius: 5, backgroundColor: colors.acc },
  seg: { flexDirection: "row", marginTop: 14, borderRadius: 22, borderWidth: 1, borderColor: colors.line2, padding: 3, backgroundColor: colors.glass },
  segBtn: { flex: 1, height: 36, borderRadius: 18, alignItems: "center", justifyContent: "center" },
  segOn: { backgroundColor: colors.surf3 },
  segText: { color: colors.ink2, fontFamily: font.sb, fontSize: 13.5 },
  segTextOn: { color: colors.ink },
  checkLead: { color: colors.ink2, fontFamily: font.r, fontSize: 12.5, lineHeight: 17, padding: 12, paddingBottom: 4 },
  check: { flexDirection: "row", alignItems: "center", gap: 10, paddingHorizontal: 12, paddingVertical: 9, borderTopWidth: 1, borderTopColor: colors.line },
  checkK: { color: colors.ink2, fontFamily: font.r, fontSize: 14, flex: 1 },
  checkV: { color: colors.ink, fontFamily: font.sb, fontSize: 13.5, flexShrink: 1 },
  warnCard: { marginTop: 12, borderRadius: 14, borderWidth: 1, borderColor: "rgba(246,203,98,0.5)", backgroundColor: colors.warnBg, padding: 12, gap: 6 },
  warnTitle: { color: colors.ink, fontFamily: font.b, fontSize: 14.5, flex: 1 },
  warnBody: { color: colors.ink2, fontFamily: font.r, fontSize: 12.5, lineHeight: 17 },
  // CDS 75b2656 must-fix 8: 32 pt secondary buttons (sbtn) under the banner text.
  warnActions: { flexDirection: "row", flexWrap: "wrap", gap: 8, marginTop: 4 },
  sbtn: { height: 32, borderRadius: 16, paddingHorizontal: 14, alignItems: "center", justifyContent: "center", backgroundColor: colors.surf3, borderWidth: 1, borderColor: colors.line2 },
  sbtnAcc: { backgroundColor: colors.accBg, borderColor: "rgba(61,130,115,0.45)" },
  sbtnText: { color: colors.ink, fontFamily: font.sb, fontSize: 13.5 },
  rawLine: { color: colors.ink2, fontFamily: font.sb, fontSize: 12.5, marginTop: 10 },
  note: { color: colors.ink3, fontFamily: font.r, fontSize: 12, lineHeight: 16, marginTop: 10 },
}));
