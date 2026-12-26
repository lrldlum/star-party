import { useCallback, useEffect, useState } from "react";
import { Pressable, Text, View } from "react-native";
import { api } from "./api";
import { colors, font } from "./theme";
import { themedSheet } from "./themedStyles";

type Prefs = { join_requests: boolean; party_reminders: boolean; stalled_rigs: boolean };

const ROWS: { key: keyof Prefs; label: string; detail: string }[] = [
  { key: "join_requests", label: "Join requests", detail: "When someone is waiting for host approval." },
  { key: "party_reminders", label: "Club night reminders", detail: "When a scheduled party is about to start." },
  { key: "stalled_rigs", label: "Stalled rig alerts", detail: "When a member's rig stops sending frames." },
];

export function NotificationPrefs({ web = false }: { web?: boolean }) {
  const [prefs, setPrefs] = useState<Prefs | null>(null);
  const [error, setError] = useState("");
  const load = useCallback(async () => {
    try {
      const body = await api("/api/me/notification-prefs");
      setPrefs(body.prefs);
      setError("");
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not load notification preferences.");
    }
  }, []);
  useEffect(() => { void load(); }, [load]);

  async function toggle(key: keyof Prefs) {
    if (!prefs) return;
    const next = { ...prefs, [key]: !prefs[key] };
    setPrefs(next);
    try {
      const body = await api("/api/me/notification-prefs", { method: "PATCH", body: JSON.stringify({ [key]: next[key] }) });
      setPrefs(body.prefs);
    } catch (err) {
      setPrefs(prefs);
      setError(err instanceof Error ? err.message : "Could not save.");
    }
  }

  if (web) {
    return (
      <section className="sb-party-panel" data-testid="notification-prefs">
        <h2>Notifications</h2>
        <p>Push alerts stay off in the browser. These toggles still control phone notifications.</p>
        {ROWS.map((row) => (
          <label className="sb-check" key={row.key}>
            <input type="checkbox" checked={!!prefs?.[row.key]} disabled={!prefs} onChange={() => void toggle(row.key)} data-testid={`pref-${row.key}`} />
            <span><strong>{row.label}</strong><small> {row.detail}</small></span>
          </label>
        ))}
        {error ? <p role="alert">{error}</p> : null}
      </section>
    );
  }

  return (
    <View testID="notification-prefs" style={{ marginTop: 18 }}>
      <Text style={styles.section}>Notifications</Text>
      <Text style={styles.muted}>Turn each alert on or off. The phone asks for permission the first time.</Text>
      {ROWS.map((row) => (
        <Pressable key={row.key} onPress={() => void toggle(row.key)} style={styles.row} testID={`pref-${row.key}`} accessibilityRole="switch" accessibilityState={{ checked: !!prefs?.[row.key] }}>
          <View style={{ flex: 1 }}>
            <Text style={styles.label}>{row.label}</Text>
            <Text style={styles.muted}>{row.detail}</Text>
          </View>
          <Text style={styles.value}>{prefs?.[row.key] ? "On" : "Off"}</Text>
        </Pressable>
      ))}
      {error ? <Text style={styles.err}>{error}</Text> : null}
    </View>
  );
}

const styles = themedSheet(() => ({
  section: { color: colors.ink, fontFamily: font.b, fontSize: 18, marginBottom: 6 },
  muted: { color: colors.ink3, fontFamily: font.r, fontSize: 13 },
  label: { color: colors.ink, fontFamily: font.b, fontSize: 15 },
  value: { color: colors.acc, fontFamily: font.b, fontSize: 14 },
  row: { flexDirection: "row", alignItems: "center", gap: 12, minHeight: 52, borderBottomWidth: 1, borderBottomColor: colors.line, paddingVertical: 8 },
  err: { color: colors.err, marginTop: 8, fontFamily: font.r },
}));
