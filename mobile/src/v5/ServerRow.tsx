// v5 sign-in "Server" disclosure (01a / 01b): reachability chip (Reachable / Checking… / Can't reach), the custom URL
// field behind a disclosure, and the 01b error banner with Retry / Use auto server. Hidden behind a fixed
// "This site" chip when the backend serves the web app itself (same origin).
import { useCallback, useEffect, useState } from "react";
import { Pressable, Text, TextInput, View } from "react-native";
import { defaultServer, getServer, isSameOriginWeb, setServer } from "../api";
import { probeServer } from "../serverConfig";
import { colors, font, radii } from "../theme";
import { Banner, Chip, Icon } from "./ui";
import { themedSheet } from "../themedStyles";

export type Reach = "checking" | "ok" | "down";

export function useServerField() {
  const [server, setValue] = useState("");
  const [reach, setReach] = useState<Reach>("checking");
  const check = useCallback(async (url?: string) => {
    const target = (url ?? server).trim() || (await getServer());
    setReach("checking");
    const r = await probeServer(target);
    setReach(r.ok ? "ok" : "down");
  }, [server]);
  useEffect(() => { void getServer().then((s) => { setValue(s); void check(s); }); }, []);
  return { server, setValue, reach, check };
}

export function ServerRow({ server, setValue, reach, check }: ReturnType<typeof useServerField>) {
  const [open, setOpen] = useState(false);
  const same = isSameOriginWeb();
  const chip = reach === "ok" ? <Chip text="Reachable" tone={colors.acc} bg={colors.accBg} dot={colors.acc} />
    : reach === "checking" ? <Chip text="Checking…" tone={colors.warn} bg={colors.warnBg} dot={colors.warn} />
    : <Chip text="Can't reach" tone={colors.err} bg={colors.errBg} dot={colors.err} />;
  return (
    <View>
      <Pressable style={s.row} onPress={() => !same && setOpen((o) => !o)} accessibilityRole="button" testID="server-disclosure">
        <Text style={s.label}>Server</Text>
        <Text style={s.value} numberOfLines={1}>{same ? "This site" : server.replace(/^https?:\/\//, "") || "auto"}</Text>
        {chip}
        {!same ? <Icon name={open ? "chevu" : "chev"} size={16} color={colors.ink3} /> : null}
      </Pressable>
      {open && !same ? (
        <View style={{ marginTop: 10, gap: 8 }}>
          <TextInput style={s.field} autoCapitalize="none" autoCorrect={false} keyboardType="url" value={server} onChangeText={setValue}
            onEndEditing={() => check()} placeholder="https://app.polaroystarparty.com" placeholderTextColor={colors.ink3} testID="server-input" />
          <Pressable onPress={async () => { await setServer(server.trim()); void check(); }} style={s.save}><Text style={s.saveText}>Save server</Text></Pressable>
        </View>
      ) : null}
      {reach === "down" ? (
        <Banner tone="err" title="Can't reach the party server" body="Check your connection, or switch back to the automatic server." testID="server-error-banner">
          <View style={{ flexDirection: "row", gap: 16, marginTop: 6 }}>
            <Pressable onPress={() => check()} accessibilityRole="button" testID="server-retry"><Text style={[s.saveText, { color: colors.err }]}>Retry</Text></Pressable>
            {!same ? (
              <Pressable onPress={async () => { const d = defaultServer(); setValue(d); await setServer(d); void check(d); }} accessibilityRole="button" testID="server-auto">
                <Text style={s.saveText}>Use auto server</Text>
              </Pressable>
            ) : null}
          </View>
        </Banner>
      ) : null}
    </View>
  );
}

const s = themedSheet(() => ({
  row: { minHeight: 48, flexDirection: "row", alignItems: "center", gap: 10, borderTopWidth: 1, borderTopColor: colors.hair, paddingTop: 12, marginTop: 4 },
  label: { color: colors.ink2, fontSize: 13, fontFamily: font.sb },
  value: { flex: 1, color: colors.ink3, fontSize: 13, fontFamily: font.r, textAlign: "right" },
  field: { height: 56, borderRadius: radii.field, backgroundColor: colors.field, borderWidth: 1, borderColor: colors.fieldLine, color: colors.ink, fontSize: 15, fontFamily: font.r, paddingHorizontal: 16 },
  save: { alignSelf: "flex-start", paddingVertical: 4 },
  saveText: { color: colors.acc, fontSize: 14, fontFamily: font.sb },
}));
