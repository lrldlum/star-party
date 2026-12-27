// Phone live dashboard. Same session numbers as the Windows 1.0.3.3 screen, stacked for a phone.
import { useEffect, useState } from "react";
import { Image, Platform, Pressable, StyleSheet, Text, TextInput, View } from "react-native";
import { themedSheet } from "./themedStyles";
import { colors } from "./theme";
import { api } from "./api";
import { dashboardState, goalFields, goalLabel, liveTimeLabel, plural, sessionDataLabel, type DashboardRole, type DashboardView, type TelemetryPayload } from "./dashboardModel";
import { canDemote, canPromote } from "./cohost";
import { lastRejectLine } from "./rejectReasons";
import { RejectedFramesList } from "./RejectedFrames";
import { filterDisplayName, formatExposureHours, uiLabel } from "./plainLanguage";
import { SpectatorGuide } from "./SpectatorGuide";
import type { TargetFacts } from "./targetBlurb";
import { LIVE_CANVAS } from "./appearancePref";
import { font } from "./theme";

function filterColor(name: string): string {
  const map: Record<string, string> = {
    L: colors.ink, R: "#FF7A7A", G: "#7FD88F", B: "#7FA8FF", Ha: "#F7A8C8", OIII: colors.acc, OSC: "#C9B6FF",
    SII: colors.pri, "UV/IR-cut": "#9DB8FF", "L-eXtreme": "#F7A8C8", Other: colors.muted,
  };
  return map[name] || colors.ink;
}

type RigRecord = { id: number; name?: string; camera?: { color?: string }; filter?: { model?: string } | null };

export function LiveTabs({ tab, onChange }: { tab: "dashboard" | "frames" | "timeline"; onChange: (tab: "dashboard" | "frames" | "timeline") => void }) {
  const items = [
    ["dashboard", "Dashboard"],
    ["frames", "Frames"],
    ["timeline", "Timeline"],
  ] as const;
  return (
    <View style={styles.tabs} testID="live-tabs">
      {items.map(([id, label]) => (
        <Pressable key={id} testID={`live-tab-${id}`} accessibilityRole="tab" accessibilityState={{ selected: tab === id }} onPress={() => onChange(id)} style={[styles.tab, tab === id && styles.tabOn]}>
          <Text style={[styles.tabText, tab === id && styles.tabTextOn]}>{label}</Text>
        </Pressable>
      ))}
    </View>
  );
}

export function DashboardPanel({
  payload, role, viewerId, partyId, imageUrl, darkSkyUrl, liveTime, live, subtitle, members, onOpenFrames, onStartImaging,
  failoverBanner, isHost, onPromote, onDemote,
  plainLanguage = false, showPlainToggle = false, onTogglePlainLanguage, targetName, targetFacts, showSpectatorGuide = false,
  showPreview = true,
}: {
  payload: TelemetryPayload | null;
  role: DashboardRole;
  viewerId?: string | null;
  partyId?: string;
  imageUrl?: string | null;
  darkSkyUrl?: string | null;
  liveTime?: string | null;
  live?: boolean;
  subtitle?: string;
  members?: Array<{ id?: number | string; display_name?: string; is_host?: boolean; role?: string | null }>;
  onOpenFrames?: () => void;
  onStartImaging?: () => void;
  failoverBanner?: string | null;
  isHost?: boolean;
  onPromote?: (memberId: string) => void;
  onDemote?: (memberId: string) => void;
  plainLanguage?: boolean;
  showPlainToggle?: boolean;
  onTogglePlainLanguage?: (on: boolean) => void;
  targetName?: string | null;
  targetFacts?: TargetFacts | null;
  showSpectatorGuide?: boolean;
  showPreview?: boolean;
}) {
  const view = dashboardState(payload, role, new Date(), { members });
  const [goalsOpen, setGoalsOpen] = useState(false);
  const [masterKind, setMasterKind] = useState<"standard" | "dark-sky">("standard");
  const shownUrl = masterKind === "dark-sky" && darkSkyUrl ? darkSkyUrl : imageUrl;
  if (goalsOpen && partyId) {
    return (
      <View testID="live-dashboard-panel" style={{ flex: 1 }}>
        <GoalSheet visible partyId={partyId} payload={payload} onClose={() => setGoalsOpen(false)} />
      </View>
    );
  }
  const rejectedPct = view.accepted + view.rejected > 0 ? Math.round(view.rejected / (view.accepted + view.rejected) * 1000) / 10 : 0;
  const sessionData = sessionDataLabel(view.storage.usedGb, view.storage.line, !!live);
  void viewerId;
  return (
    <View testID="live-dashboard-panel" style={{ gap: 12 }}>
      {failoverBanner ? <Text style={styles.failover} testID="failover-banner">{failoverBanner}</Text> : null}
      <View style={styles.head}>
        {live ? <Text style={styles.live} testID="live-badge">LIVE</Text> : <Text style={styles.closed}>Closed</Text>}
        <View style={{ flex: 1, minWidth: 0 }}>
          <Text style={styles.title} numberOfLines={2}>{view.title}</Text>
          <Text style={styles.sub}>{view.empty ? "Waiting for the first sub." : (subtitle || plural(view.activeCount, "active rig", "active rigs"))}</Text>
        </View>
      </View>
      {showSpectatorGuide ? (
        <SpectatorGuide
          targetName={targetName || view.title}
          facts={targetFacts}
          plain={plainLanguage}
          showToggle={showPlainToggle}
          onToggle={(on) => onTogglePlainLanguage?.(on)}
        />
      ) : null}
      <View style={styles.statRow}>
        <StatBox testID="kpi-array" k={uiLabel("liveTime", plainLanguage)} v={liveTimeLabel(liveTime, new Date(), !!live)} />
        <StatBox testID="kpi-integration" k={uiLabel("totalIntegration", plainLanguage)} v={view.empty ? "—" : formatExposureHours(view.integrationHours, plainLanguage)} />
      </View>
      {showPreview ? (
      <Pressable onPress={onOpenFrames} style={styles.imageCard} accessibilityRole="button" accessibilityLabel="Open the live stack">
        {shownUrl ? <Image source={{ uri: shownUrl }} style={styles.image} resizeMode="contain" testID="phone-live-image" /> : <Text style={styles.canvasWait}>Waiting for the first preview.</Text>}
      </Pressable>
      ) : null}
      {darkSkyUrl ? (
        <View style={styles.rowBetween} testID="master-variant-toggle">
          <Pressable onPress={() => setMasterKind("standard")} testID="master-standard" accessibilityRole="button"><Text style={masterKind === "standard" ? styles.tabTextOn : styles.muted}>Standard</Text></Pressable>
          <Pressable onPress={() => setMasterKind("dark-sky")} testID="master-dark-sky" accessibilityRole="button"><Text style={masterKind === "dark-sky" ? styles.tabTextOn : styles.muted}>Dark-sky weighted</Text></Pressable>
        </View>
      ) : null}
      <View style={styles.card} testID="phone-session-stats">
        <Text style={styles.label}>{uiLabel("sessionStats", plainLanguage)}</Text>
        <StatLine icon="▦" k={uiLabel("integration", plainLanguage)} v={view.empty ? "—" : formatExposureHours(view.integrationHours, plainLanguage)} testID="kpi-accept" />
        <StatLine icon="▣" k={uiLabel("acceptedFrames", plainLanguage)} v={String(view.accepted)} />
        <StatLine icon="✕" k={uiLabel("rejected", plainLanguage)} v={`${view.rejected} (${rejectedPct}%)`} />
        {(view.lastRejectReason || lastRejectLine(view.rejections)) ? <Text testID="last-reject-reason" style={styles.muted}>{view.lastRejectReason || lastRejectLine(view.rejections)}</Text> : null}
        <StatLine icon="☺" k={uiLabel("activeRigs", plainLanguage)} v={`${view.activeCount} / ${view.rigCount}`} />
        <StatLine icon="▭" k={uiLabel("sessionData", plainLanguage)} v={sessionData} testID="joiner-storage" />
      </View>
      <View style={styles.card}>
        <Text style={styles.label}>{uiLabel("integrationByFilter", plainLanguage)}</Text>
        {view.filters.length ? view.filters.map((row) => {
          const label = goalLabel(row.name);
          const hours = row.goalHours
            ? `${formatExposureHours(row.hoursNumber, plainLanguage)} / ${formatExposureHours(row.goalHours, plainLanguage)}`
            : formatExposureHours(row.hoursNumber, plainLanguage);
          const pct = row.goalHours && row.percent != null ? `${Math.round(row.percent * 100)}%` : "";
          return (
            <View key={row.name} style={styles.filterRow}>
              <Text style={[styles.filterName, { color: filterColor(row.name) }]} accessibilityLabel={label.title || label.text} {...(Platform.OS === "web" && label.title ? { title: label.title } : {})}>{plainLanguage ? filterDisplayName(row.name, true) : label.text}</Text>
              <Text style={styles.filterHours}>{hours}</Text>
              <Text style={styles.filterPct}>{pct}</Text>
              <View style={styles.track}><View style={[styles.fill, { width: `${Math.max(4, row.share * 100)}%`, backgroundColor: filterColor(row.name) }]} /></View>
            </View>
          );
        }) : <Text style={styles.muted}>No accepted frames yet.</Text>}
      </View>
      <View style={styles.card}>
        <View style={styles.rowBetween}>
          <Text style={styles.label}>{uiLabel("contributors", plainLanguage)} ({plural(view.activeCount, plainLanguage ? "Active telescope" : "Active Rig", plainLanguage ? "Active telescopes" : "Active Rigs")})</Text>
          {partyId ? <Pressable onPress={() => setGoalsOpen(true)} style={styles.goalBtn} testID="open-filter-goals" accessibilityRole="button"><Text style={styles.goalBtnText}>Goals</Text></Pressable> : null}
        </View>
        {view.empty ? <Text testID="dashboard-empty" style={styles.muted}>Waiting for the first sub.</Text> : view.rigs.map((rig) => <RigRow key={rig.id || rig.name} rig={rig} plain={plainLanguage} isHost={!!isHost} onPromote={onPromote} onDemote={onDemote} />)}
      </View>
      {role === "host" && onStartImaging ? (
        <Pressable onPress={onStartImaging} style={styles.save} testID="start-imaging" accessibilityRole="button">
          <Text style={styles.saveText}>Start Imaging</Text>
        </Pressable>
      ) : null}
    </View>
  );
}

function GoalSheet({ visible, partyId, payload, onClose }: { visible: boolean; partyId: string; payload: TelemetryPayload | null; onClose: () => void }) {
  const [rigs, setRigs] = useState<RigRecord[]>([]);
  const [drafts, setDrafts] = useState<Record<string, Record<string, string>>>({});
  const [note, setNote] = useState("");
  useEffect(() => {
    if (!visible) return;
    api("/api/me/rigs").then((body) => setRigs(body?.rigs || [])).catch(() => setRigs([]));
  }, [visible]);
  async function save(rig: RigRecord) {
    const saved = (payload?.filter_goals || []).find((row) => String(row.rig_id) === String(rig.id))?.goals || {};
    const shooting = (payload?.array || []).find((row) => String(row.rig_id) === String(rig.id))?.filter;
    const fields = goalFields([rig.filter?.model, shooting, rig.camera?.color === "osc" ? "OSC / no filter" : ""].filter((name): name is string => !!name && name !== "—"), Object.keys(saved));
    const goals: Record<string, number | null> = {};
    for (const name of fields) {
      const raw = drafts[String(rig.id)]?.[name];
      const value = raw == null ? (saved[name] ?? "") : raw;
      goals[name] = value === "" ? null : Number(value);
    }
    try {
      await api(`/api/parties/${encodeURIComponent(partyId)}/filter-goals`, { method: "PUT", body: JSON.stringify({ rig_id: rig.id, goals }) });
      setNote("Saved");
    } catch {
      setNote("Could not save filter goals.");
    }
  }
  if (!visible) return null;
  return (
      <View style={styles.sheet} testID="filter-goals-sheet">
          <View style={styles.rowBetween}>
            <Text style={styles.title}>Filter goals</Text>
            <Pressable onPress={onClose} style={styles.goalBtn} accessibilityRole="button"><Text style={styles.goalBtnText}>Done</Text></Pressable>
          </View>
          {note ? <Text style={styles.sub}>{note}</Text> : null}
          {rigs.length ? rigs.map((rig) => {
            const saved = (payload?.filter_goals || []).find((row) => String(row.rig_id) === String(rig.id))?.goals || {};
            const shooting = (payload?.array || []).find((row) => String(row.rig_id) === String(rig.id))?.filter;
            const fields = goalFields([rig.filter?.model, shooting, rig.camera?.color === "osc" ? "OSC / no filter" : ""].filter((name): name is string => !!name && name !== "—"), Object.keys(saved));
            return (
              <View key={rig.id} testID="filter-goals" style={{ gap: 8 }}>
                <Text style={styles.filterHours}>{rig.name || "Rig"} goals (hours)</Text>
                {fields.map((name) => {
                  const label = goalLabel(name);
                  const current = drafts[String(rig.id)]?.[name] ?? (saved[name] != null ? String(saved[name]) : "");
                  return (
                    <View key={name} style={styles.goalRow}>
                      <Text style={styles.filterName} accessibilityLabel={label.title || label.text} {...(Platform.OS === "web" && label.title ? { title: label.title } : {})}>{label.text}</Text>
                      <TextInput
                        value={current}
                        onChangeText={(text) => setDrafts((prev) => ({ ...prev, [String(rig.id)]: { ...(prev[String(rig.id)] || {}), [name]: text } }))}
                        keyboardType="decimal-pad"
                        style={styles.goalInput}
                        accessibilityLabel={`${rig.name || "Rig"} ${name} goal hours`}
                      />
                    </View>
                  );
                })}
                <Pressable onPress={() => void save(rig)} style={styles.save} accessibilityRole="button"><Text style={styles.saveText}>Save goals</Text></Pressable>
              </View>
            );
          }) : <Text style={styles.muted}>Add a rig to set a goal.</Text>}
      </View>
  );
}

function StatBox({ k, v, testID }: { k: string; v: string; testID: string }) {
  return (
    <View style={styles.statBox} testID={testID}>
      <Text style={styles.statValue} numberOfLines={1} adjustsFontSizeToFit minimumFontScale={0.75}>{v}</Text>
      <Text style={styles.statLabel}>{k}</Text>
    </View>
  );
}

function StatLine({ icon, k, v, testID }: { icon: string; k: string; v: string; testID?: string }) {
  return (
    <View style={styles.statLine} testID={testID}>
      <Text style={styles.statIcon}>{icon}</Text>
      <Text style={[styles.sub, { flex: 1 }]}>{k}</Text>
      <Text style={styles.filterHours} numberOfLines={1}>{v}</Text>
    </View>
  );
}

function RigRow({ rig, plain, isHost, onPromote, onDemote }: { rig: DashboardView["rigs"][number]; plain?: boolean; isHost?: boolean; onPromote?: (memberId: string) => void; onDemote?: (memberId: string) => void }) {
  const [open, setOpen] = useState(false);
  const member = { id: rig.memberId, is_host: rig.host, role: rig.cohost ? "co-host" : "contributor" };
  const exposure = plain ? rig.exposureLine.replace(/^OSC(?: \/ no filter)?\b/, "Color camera") : rig.exposureLine;
  const hours = plain ? formatExposureHours(Number(rig.hoursAcc) || 0, true) : rig.integrationText;
  return (
    <View testID={`rig-${rig.name}`} accessibilityLabel={`${rig.name} ${rig.status} ${rig.healthLabel}`} style={{ gap: 6 }}>
      <View style={styles.rig}>
        <View style={{ flex: 1, minWidth: 0, gap: 3 }}>
          <Text style={styles.rigName}>{rig.name}{rig.host ? "  Host" : ""}</Text>
          {rig.cohost ? <Text style={styles.cohostBadge} testID={`cohost-badge-${rig.memberId || rig.name}`}>CO-HOST</Text> : null}
          <Text style={styles.muted}>{rig.bortle != null ? `Bortle ${rig.bortle}` : "Bortle —"}{rig.skyLabel ? ` · ${rig.skyLabel}` : ""}</Text>
          <Text style={styles.muted}>{exposure}</Text>
          <Text style={styles.healthMeta} testID={`frames-${rig.name}`}>{rig.framesText} frames · HFR {rig.hfrText}</Text>
          <Text style={styles.healthMeta} testID={`last-frame-${rig.name}`}>{rig.lastFrameText}</Text>
          {rig.departed ? <Text style={styles.muted} testID={`departed-${rig.memberId || rig.name}`}>Left the party</Text> : null}
          {canPromote({ is_host: isHost }, member) && rig.memberId && !rig.departed ? (
            <Text onPress={() => onPromote?.(rig.memberId)} style={styles.roleBtn} testID={`promote-${rig.memberId}`}>Make co-host</Text>
          ) : null}
          {canDemote({ is_host: isHost }, member) && rig.memberId && !rig.departed ? (
            <Text onPress={() => onDemote?.(rig.memberId)} style={styles.roleBtn} testID={`demote-${rig.memberId}`}>Remove co-host</Text>
          ) : null}
        </View>
        <View style={{ alignItems: "flex-end", gap: 4 }}>
          <Text style={styles.status}>{rig.status}</Text>
          <Text style={[styles.healthBadge, healthTone(rig.health)]} testID={`health-${rig.health}`}>{rig.healthLabel}</Text>
          <Text style={styles.muted}>{hours}</Text>
          <Pressable onPress={() => setOpen(!open)} testID={`stack-weight-${rig.name}`} accessibilityRole="button" accessibilityLabel={`Stack weight ${rig.stackWeightText}. ${rig.stackWeightDetail}`} style={styles.weightPill}>
            <Text style={styles.weightPillText}>Stack weight {rig.stackWeightText}</Text>
          </Pressable>
        </View>
      </View>
      {open ? (
        <View testID={`stack-weight-detail-${rig.name}`} style={styles.weightDetail}>
          <Text style={styles.muted}>{rig.stackWeightDetail}</Text>
          {rig.subs.map((sub) => (
            <View key={sub.id} testID={`stack-weight-sub-${sub.id}`} style={styles.weightSub}>
              <Text style={styles.muted} numberOfLines={1}>{sub.label}</Text>
              <Text style={styles.weightPillText}>{sub.stackWeightText}</Text>
            </View>
          ))}
        </View>
      ) : null}
    </View>
  );
}

function healthTone(health: DashboardView["rigs"][number]["health"]) {
  if (health === "active") return { color: colors.acc, borderColor: colors.acc };
  if (health === "slow") return { color: colors.pri, borderColor: colors.pri };
  if (health === "stale") return { color: colors.err, borderColor: colors.errLine };
  return { color: colors.muted, borderColor: colors.line };
}

const styles = themedSheet(() => ({
  tabs: { flexDirection: "row", gap: 6, padding: 6, backgroundColor: colors.surf, borderTopWidth: StyleSheet.hairlineWidth, borderTopColor: colors.line },
  tab: { flex: 1, minHeight: 32, borderRadius: 16, alignItems: "center", justifyContent: "center" },
  tabOn: { backgroundColor: colors.surf3 },
  tabText: { color: colors.muted, fontFamily: font.sb, fontSize: 13 },
  tabTextOn: { color: colors.ink },
  head: { flexDirection: "row", gap: 10, alignItems: "center" },
  live: { backgroundColor: colors.live, color: "#FFFFFF", fontFamily: font.b, fontSize: 12, paddingHorizontal: 8, paddingVertical: 4, borderRadius: 11, overflow: "hidden", flexShrink: 0 },
  failover: { color: colors.pri, fontFamily: font.b, fontSize: 15, paddingVertical: 8 },
  cohostBadge: { color: colors.pri, fontFamily: font.b, fontSize: 12, letterSpacing: 0.6 },
  roleBtn: { color: colors.acc, fontFamily: font.sb, fontSize: 13, marginTop: 4 },
  closed: { color: colors.pri, fontFamily: font.b, fontSize: 15 },
  title: { color: colors.ink, fontFamily: font.b, fontSize: 24, lineHeight: 28 },
  sub: { color: colors.muted, fontFamily: font.r, fontSize: 15, lineHeight: 20 },
  statRow: { flexDirection: "row", gap: 8 },
  statBox: { flex: 1, backgroundColor: colors.surf, borderRadius: 12, padding: 12, alignItems: "center", borderWidth: StyleSheet.hairlineWidth, borderColor: colors.line },
  statValue: { color: colors.ink, fontFamily: font.b, fontSize: 22, fontVariant: ["tabular-nums"] },
  statLabel: { color: colors.muted, fontFamily: font.m, fontSize: 13, marginTop: 2 },
  imageCard: { width: "100%", aspectRatio: 6248 / 4176, maxHeight: 200, borderRadius: 12, overflow: "hidden", backgroundColor: LIVE_CANVAS, alignItems: "center", justifyContent: "center" },
  canvasWait: { color: "#F5F5F7", fontFamily: font.r, fontSize: 15, lineHeight: 20 },
  image: { width: "100%", height: "100%", objectFit: "contain" } as never,
  label: { color: colors.ink, fontFamily: font.b, fontSize: 17 },
  card: {
    backgroundColor: colors.surf, borderRadius: 12, padding: 12, gap: 8, borderWidth: StyleSheet.hairlineWidth, borderColor: colors.line,
  },
  filterRow: { gap: 4 },
  filterName: { color: colors.ink, fontFamily: font.b, fontSize: 16, minWidth: 36 },
  filterHours: { color: colors.ink, fontFamily: font.sb, fontSize: 15 },
  filterPct: { color: colors.muted, fontFamily: font.m, fontSize: 13 },
  track: { height: 6, borderRadius: 4, backgroundColor: colors.track, overflow: "hidden" },
  fill: { height: 6, borderRadius: 4 },
  muted: { color: colors.muted, fontFamily: font.r, fontSize: 15 },
  rowBetween: { flexDirection: "row", alignItems: "center", justifyContent: "space-between" },
  goalBtn: { minHeight: 44, minWidth: 44, paddingHorizontal: 12, alignItems: "center", justifyContent: "center" },
  goalBtnText: { color: colors.acc, fontFamily: font.sb, fontSize: 15 },
  rig: { flexDirection: "row", gap: 10, paddingVertical: 8 },
  weightPill: { minHeight: 24, paddingHorizontal: 8, borderRadius: 12, backgroundColor: colors.surf3, justifyContent: "center" },
  weightPillText: { color: colors.acc, fontFamily: font.sb, fontSize: 12 },
  weightDetail: { paddingLeft: 4, gap: 4 },
  weightSub: { flexDirection: "row", justifyContent: "space-between", gap: 8 },
  rigName: { color: colors.ink, fontFamily: font.b, fontSize: 16 },
  status: { color: colors.acc, fontFamily: font.b, fontSize: 13, textTransform: "capitalize" },
  healthMeta: { color: colors.muted, fontFamily: font.r, fontSize: 13, lineHeight: 18 },
  healthBadge: { fontFamily: font.b, fontSize: 12, paddingHorizontal: 8, paddingVertical: 3, borderRadius: 99, borderWidth: 1, overflow: "hidden" },
  statLine: { flexDirection: "row", alignItems: "center", gap: 8, minHeight: 32 },
  statIcon: { color: colors.acc, fontFamily: font.b, fontSize: 16, width: 22 },
  sheetBackdrop: { flex: 1, backgroundColor: colors.backdrop, justifyContent: "flex-end" },
  sheet: { backgroundColor: colors.sheet, borderTopLeftRadius: 16, borderTopRightRadius: 16, padding: 16, gap: 12, maxHeight: "80%" },
  goalRow: { flexDirection: "row", alignItems: "center", gap: 8 },
  goalInput: { flex: 1, minHeight: 44, borderWidth: StyleSheet.hairlineWidth, borderColor: colors.line, borderRadius: 8, color: colors.ink, fontSize: 16, paddingHorizontal: 10, backgroundColor: colors.field },
  save: { height: 32, borderRadius: 16, backgroundColor: colors.pri, alignItems: "center", justifyContent: "center" },
  saveText: { color: colors.priInk, fontFamily: font.b, fontSize: 14 },
}));
