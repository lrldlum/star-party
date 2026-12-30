// Close a party, pick which open party the ASIAIR feeds, and reopen one closed for inactivity.
// Buttons only. No keyboard shortcut.
import { useEffect, useState } from "react";
import { Modal, Pressable, Text, View } from "react-native";
import { api } from "./api";
import { FinalMastersPanel } from "./FinalMastersPanel";
import { PartyRecapCard } from "./PartyRecapCard";
import { formatPartyTime } from "./partyTime";
import { colors, font, isDesktopStarboard } from "./theme";
import { themedSheet } from "./themedStyles";
import { LANDSCAPE_MODAL_ORIENTATIONS } from "./modalOrientations";

type Choice = { id: number; name: string; selected?: boolean };

type PartyLike = {
  id: number;
  name?: string;
  status?: string;
  state?: string;
  is_host?: boolean;
  my_role?: string | null;
  rights?: { end?: boolean } | null;
  created_at?: string | null;
  closed_at?: string | null;
  close_reason?: string | null;
  can_reopen?: boolean;
  needs_ingest_choice?: boolean;
  ingest_choices?: Choice[];
};

function usePureRedNight() {
  const [night, setNight] = useState(false);
  useEffect(() => {
    if (typeof document === "undefined") return;
    const root = document.documentElement;
    const read = () => setNight(root.classList.contains("night"));
    read();
    const watch = new MutationObserver(read);
    watch.observe(root, { attributes: true, attributeFilter: ["class"] });
    return () => watch.disconnect();
  }, []);
  return night;
}

function palette(night: boolean) {
  if (night) {
    return { ink: "#ff0000", muted: "#fa0000", bg: "#100000", panel: "#210000", line: "#780000", accent: "#ff0000", on: "#100000" };
  }
  if (isDesktopStarboard()) {
    return { ink: "#f2f6fc", muted: "#a8b7ca", bg: "#080f1c", panel: "#111d2b", line: "#304257", accent: "#21dce8", on: "#080f1c" };
  }
  return { ink: colors.ink, muted: colors.ink3, bg: colors.bg, panel: colors.surf, line: colors.line, accent: colors.pri, on: colors.priInk };
}

export function PartyLifecycle({ party, onChanged }: { party: PartyLike; onChanged?: (next?: any) => void }) {
  const night = usePureRedNight();
  const tone = palette(night);
  const [confirming, setConfirming] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const closed = party.status === "closed" || party.state === "ended";
  const canClose = !closed && (party.is_host || party.my_role === "co-host" || !!party.rights?.end);
  const choices = party.ingest_choices || [];
  const showFeed = !!party.is_host && (choices.length > 1 || !!party.needs_ingest_choice);

  async function closeParty() {
    setBusy(true);
    setError("");
    try {
      const next = await api(`/api/parties/${party.id}/end`, { method: "POST" });
      setConfirming(false);
      onChanged?.(next);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not close the party.");
    } finally {
      setBusy(false);
    }
  }

  async function reopen() {
    setBusy(true);
    setError("");
    try {
      const next = await api(`/api/parties/${party.id}/reopen`, { method: "POST" });
      onChanged?.(next);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not reopen the party.");
    } finally {
      setBusy(false);
    }
  }

  async function feed(id: number) {
    setBusy(true);
    setError("");
    try {
      await api(`/api/parties/${id}/ingest`, { method: "POST" });
      onChanged?.();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not choose the party.");
    } finally {
      setBusy(false);
    }
  }

  if (!canClose && !closed && !showFeed && !party.created_at) return null;
  return (
    <View style={[styles.box, { backgroundColor: tone.panel, borderColor: tone.line }]} testID="party-lifecycle">
      {party.created_at ? <Text style={[styles.muted, { color: tone.muted }]}>Started {formatPartyTime(party.created_at)}</Text> : null}
      {closed ? (
        <View>
          <Text style={[styles.badge, { color: tone.accent }]} testID="party-closed-label">Closed</Text>
          {party.closed_at ? <Text style={[styles.muted, { color: tone.muted }]}>Ended {formatPartyTime(party.closed_at)}</Text> : null}
          {party.close_reason === "inactivity" ? (
            <Text style={[styles.muted, { color: tone.muted }]} testID="inactivity-note">Closed for inactivity. Stacks, frames, and member data are kept.</Text>
          ) : (
            <Text style={[styles.muted, { color: tone.muted }]}>Stacks, frames, and member data are kept.</Text>
          )}
          {party.can_reopen ? (
            <Pressable style={[styles.btn, { borderColor: tone.accent }]} onPress={reopen} disabled={busy} testID="reopen-party" accessibilityRole="button">
              <Text style={[styles.btnText, { color: tone.accent }]}>{busy ? "Reopening…" : "Reopen party"}</Text>
            </Pressable>
          ) : null}
          {party.is_host ? <FinalMastersPanel party={party} /> : null}
          <PartyRecapCard partyId={party.id} closed={closed} targetName={party.name} night={night} />
        </View>
      ) : null}
      {showFeed ? (
        <View testID="ingest-selector">
          <Text style={[styles.label, { color: tone.ink }]}>ASIAIR feeds</Text>
          <Text style={[styles.muted, { color: tone.muted }]}>
            {party.needs_ingest_choice
              ? "Choose which open party receives subs. Nothing is sent until you pick."
              : "Subs from the ASIAIR go to the party you pick."}
          </Text>
          {choices.map((choice) => (
            <Pressable key={choice.id} onPress={() => feed(choice.id)} disabled={busy}
              testID={`ingest-choice-${choice.id}`} accessibilityRole="radio" accessibilityState={{ selected: !!choice.selected }}
              style={[styles.choice, { borderColor: choice.selected ? tone.accent : tone.line }]}>
              <Text style={[styles.choiceText, { color: tone.ink }]}>{choice.selected ? "Feeding · " : ""}{choice.name}</Text>
            </Pressable>
          ))}
        </View>
      ) : null}
      {canClose ? (
        <Pressable style={[styles.btn, { borderColor: tone.accent }]} onPress={() => setConfirming(true)} testID="close-party" accessibilityRole="button">
          <Text style={[styles.btnText, { color: tone.accent }]}>Close party</Text>
        </Pressable>
      ) : null}
      {error ? <Text style={[styles.muted, { color: tone.accent }]} testID="lifecycle-error">{error}</Text> : null}
      <Modal visible={confirming} transparent animationType="fade" onRequestClose={() => setConfirming(false)} supportedOrientations={[...LANDSCAPE_MODAL_ORIENTATIONS]}>
        <View style={styles.scrim}>
          <View style={[styles.dialog, { backgroundColor: tone.panel, borderColor: tone.line }]} testID="close-confirm">
            <Text style={[styles.label, { color: tone.ink }]}>Close this party?</Text>
            <Text style={[styles.muted, { color: tone.muted }]}>
              It leaves the live list and stops taking joins and subs. Stacks, frames, final images, and member data stay.
            </Text>
            <View style={styles.row}>
              <Pressable style={[styles.btn, { borderColor: tone.line, flex: 1 }]} onPress={() => setConfirming(false)} testID="close-cancel" accessibilityRole="button">
                <Text style={[styles.btnText, { color: tone.ink }]}>Keep it open</Text>
              </Pressable>
              <Pressable style={[styles.btn, { backgroundColor: tone.accent, borderColor: tone.accent, flex: 1 }]} onPress={closeParty} disabled={busy} testID="close-confirm-yes" accessibilityRole="button">
                <Text style={[styles.btnText, { color: tone.on }]}>{busy ? "Closing…" : "Close party"}</Text>
              </Pressable>
            </View>
          </View>
        </View>
      </Modal>
    </View>
  );
}

const styles = themedSheet(() => ({
  box: { borderWidth: 1, borderRadius: 12, padding: 12, gap: 8, marginTop: 12 },
  label: { fontFamily: font.b, fontSize: 16 },
  muted: { fontFamily: font.r, fontSize: 13, lineHeight: 18 },
  badge: { fontFamily: font.b, fontSize: 13, letterSpacing: 0.6 },
  btn: { minHeight: 44, borderRadius: 8, borderWidth: 1, alignItems: "center", justifyContent: "center", paddingHorizontal: 12, marginTop: 4 },
  btnText: { fontFamily: font.b, fontSize: 14 },
  choice: { minHeight: 44, borderRadius: 8, borderWidth: 1, justifyContent: "center", paddingHorizontal: 12, marginTop: 6 },
  choiceText: { fontFamily: font.sb, fontSize: 15 },
  scrim: { flex: 1, backgroundColor: "rgba(0,0,0,0.72)", alignItems: "center", justifyContent: "center", padding: 24 },
  dialog: { width: "100%", maxWidth: 420, borderWidth: 1, borderRadius: 12, padding: 16, gap: 8 },
  row: { flexDirection: "row", gap: 8 },
}));
