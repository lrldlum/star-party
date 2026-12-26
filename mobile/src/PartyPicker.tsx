// Wizard: which party these subs go to. Lists open parties (yours first); the current pick is highlighted.
import { useEffect, useState } from "react";
import { Pressable, Text, View } from "react-native";
import { listOpenParties, partyTitle, type PartySummary } from "./parties";
import { colors, font } from "./theme";
import { themedSheet } from "./themedStyles";

export type PartyChoice = { id: string; label: string; name?: string };

export function PartyPicker({ selected, onSelect }: { selected?: string | null; onSelect: (p: PartyChoice) => void }) {
  const [parties, setParties] = useState<PartySummary[] | null>(null);
  useEffect(() => {
    listOpenParties().then((list) => {
      setParties(list.filter((p) => p.status === "live"));
      // Nothing picked yet: default to the first party you are in.
      const first = list.find((p) => p.status === "live" && p.is_member) ?? list.find((p) => p.status === "live");
      if (!selected && first) onSelect({ id: String(first.id), label: partyTitle(first), name: first.target?.name });
    }).catch(() => setParties([]));
  }, []);
  if (!parties || parties.length < 2) return null; // one party (or an old server): nothing to choose
  return (
    <View style={{ marginVertical: 8 }} testID="party-picker">
      <Text style={s.label}>Upload to which party?</Text>
      {parties.map((p) => {
        const on = String(p.id) === String(selected);
        return (
          <Pressable key={p.id} onPress={() => onSelect({ id: String(p.id), label: partyTitle(p), name: p.target?.name })}
            style={[s.row, on && s.on]} accessibilityRole="radio" accessibilityState={{ checked: on }} testID={`pick-party-${p.id}`}>
            <Text style={[s.title, on && { color: colors.amberInk }]}>{partyTitle(p)}</Text>
            <Text style={[s.muted, on && { color: colors.amberInk }]}>Host {p.host?.display_name ?? "?"}{p.is_member ? " · you're in" : ""}</Text>
          </Pressable>
        );
      })}
    </View>
  );
}

const s = themedSheet(() => ({
  label: { fontFamily: font.r, color: colors.muted, marginBottom: 6 },
  row: { borderWidth: 1, borderColor: colors.line, borderRadius: 10, padding: 10, marginBottom: 6 },
  on: { backgroundColor: colors.amber, borderColor: colors.amber },
  title: { color: colors.ink, fontFamily: font.b },
  muted: { fontFamily: font.r, color: colors.muted, fontSize: 12 },
}));
