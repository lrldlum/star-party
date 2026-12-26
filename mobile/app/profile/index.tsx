// Profile: your avatar (= the active rig's photo, rig-avatars 03/06), Rigs (create, edit, duplicate, delete,
// make active) and the paired ASIAIR.
import { router, Stack, useFocusEffect } from "expo-router";
import { useCallback, useState } from "react";
import { ActionSheetIOS, Alert, Platform, Pressable, ScrollView, Text, View } from "react-native";
import { api } from "../../src/api";
import { signOut } from "../../src/session";
import { HeaderAvatar } from "../../src/HeaderAvatar";
import { ReconnectChip } from "../../src/ReconnectBanner";
import { RigAvatar } from "../../src/RigAvatar";
import { Icon } from "../../src/v5/ui";
import { asiair, useAsiair } from "../../src/asiair/rn/controller";
import { presentDrives } from "../../src/asiair/sessionPick";
import { fovText, type Rig, rigSubtitle } from "../../src/rigs";
import { BortleEditor } from "../../src/BortleEditor";
import { LifetimeCard } from "../../src/LifetimeCard";
import { asLifetime, type LifetimeStats } from "../../src/lifetime";
import { NotificationPrefs } from "../../src/NotificationPrefs";
import { colors, font } from "../../src/theme";
import { withV5 } from "../../src/v5/withV5";
import { NightModeToggle } from "../../src/NightMode";
import { AppearanceSegmented, AppearanceToggle } from "../../src/Appearance";
import { themedSheet } from "../../src/themedStyles";

function Profile() {
  const [rigs, setRigs] = useState<(Rig & { photo?: any; blurhash?: string | null })[]>([]);
  const [me, setMe] = useState<any>(null);
  const [lifetime, setLifetime] = useState<LifetimeStats | null>(null);
  const [error, setError] = useState("");
  const a = useAsiair();

  const load = useCallback(async () => {
    try {
      setRigs((await api("/api/me/rigs")).rigs || []);
      api("/api/me").then((m) => {
        setMe(m?.user ? { ...m.user, name: m.user.display_name || "You" } : null);
        if (m?.lifetime) setLifetime(asLifetime(m.lifetime));
      }).catch(() => {});
      api("/api/me/lifetime").then((body) => setLifetime(asLifetime(body))).catch(() => {});
      setError("");
    } catch (e) {
      setError(e instanceof Error ? e.message : "Could not load your rigs.");
    }
  }, []);
  useFocusEffect(useCallback(() => { load(); }, [load]));

  async function act(path: string, method = "POST") {
    try {
      await api(path, { method });
      await load();
    } catch (e) {
      setError(e instanceof Error ? e.message : "That didn't work.");
    }
  }

  function more(r: Rig) {
    const opts = [...(!r.is_default ? ["Make active"] : []), "Duplicate", "Delete", "Cancel"];
    const run = (label: string) => {
      if (label === "Make active") void act(`/api/me/rigs/${r.id}/default`);
      if (label === "Duplicate") void act(`/api/me/rigs/${r.id}/duplicate`);
      if (label === "Delete") remove(r);
    };
    if (Platform.OS === "ios") ActionSheetIOS.showActionSheetWithOptions({ options: opts, cancelButtonIndex: opts.length - 1, destructiveButtonIndex: opts.indexOf("Delete") }, (i) => run(opts[i]));
    else Alert.alert(r.name, undefined, opts.map((o) => ({ text: o, style: o === "Cancel" ? "cancel" : o === "Delete" ? "destructive" : "default", onPress: () => run(o) })) as any);
  }

  function remove(r: Rig) {
    Alert.alert(`Delete ${r.name}?`, "Subs and masters you already shot keep their rig details.", [
      { text: "Cancel", style: "cancel" },
      { text: "Delete", style: "destructive", onPress: () => act(`/api/me/rigs/${r.id}`, "DELETE") },
    ]);
  }

  const active = rigs.find((r) => r.is_default) ?? null;
  return (
    <ScrollView style={s.screen} contentContainerStyle={{ paddingBottom: 40 }}>
      <Stack.Screen options={{ headerRight: () => <View style={{ flexDirection: "row", alignItems: "center", gap: 6 }}><AppearanceToggle compact /><NightModeToggle compact /><ReconnectChip /><HeaderAvatar /></View> }} />
      <Text style={s.title}>Profile</Text>
      <AppearanceSegmented />
      <NightModeToggle />
      {me ? (
        <View style={[s.card, s.meCard]} testID="profile-avatar-card">
          <View>
            <RigAvatar name={active?.name ? me.name : me.name} photo={active?.photo} blurhash={active?.blurhash} size={88} ring={active?.photo ? colors.acc : undefined} ringGap={3} />
            {!active?.photo ? (
              <Pressable style={s.camBadge} onPress={() => router.push({ pathname: "/profile/rig", params: active ? { id: String(active.id), photo: "library" } : { photo: "library" } })}
                accessibilityRole="button" accessibilityLabel="Add a photo of your rig" testID="profile-add-photo">
                <Icon name="camera" size={15} color={colors.priInk} />
              </Pressable>
            ) : null}
          </View>
          <View style={{ flex: 1, minWidth: 0 }}>
            <Text style={s.name}>{me.name}</Text>
            {active?.photo ? (
              <>
                <Text style={s.gear} numberOfLines={1}>{active.camera.model} · {active.telescope.model}</Text>
                <Text style={s.mutedSm}>Active rig · shown as your avatar</Text>
              </>
            ) : <Text style={s.muted}>Your avatar is your rig. Add a photo of your setup and it shows on party cards and in chat.</Text>}
          </View>
        </View>
      ) : null}
      {me ? <LifetimeCard stats={lifetime} /> : null}
      {me ? <BortleEditor user={me} onChange={(u) => setMe({ ...u, name: u.display_name || me.name })} /> : null}
      {me ? <NotificationPrefs /> : null}
      <View style={s.head}>
        <Text style={s.section}>Rigs{rigs.length ? ` · ${rigs.length}` : ""}</Text>
        <Pressable style={[s.add, rigs.length > 0 && s.addGhost]} onPress={() => router.push("/profile/rig")} accessibilityRole="button" testID="profile-new-rig">
          <Text style={[s.addText, rigs.length > 0 && { color: colors.ink }]}>+ New rig</Text>
        </Pressable>
      </View>
      {rigs.length === 0 ? (
        <>
          <Text style={s.muted}>Your gear is private. Party members only see your rig photo, name, camera, scope and field of view.</Text>
          <View style={s.empty} testID="rigs-empty">
            <View style={s.emptyCircle}><Icon name="camera" size={30} color={colors.acc} /></View>
            <Text style={[s.emptyTitle, { textAlign: "center" }]}>No rigs yet</Text>
            <Text style={[s.muted, { textAlign: "center" }]}>Snap your camera + telescope, then pick the gear so stacking knows your image scale.</Text>
            <View style={{ flexDirection: "row", gap: 10, justifyContent: "center", marginTop: 12 }}>
              <Pressable style={s.photoBtn} onPress={() => router.push({ pathname: "/profile/rig", params: { photo: "camera" } })} testID="rigs-take-photo">
                <Icon name="camera" size={15} color={colors.acc} /><Text style={[s.photoBtnText, { color: colors.acc }]}>Take photo</Text>
              </Pressable>
              <Pressable style={s.photoBtn} onPress={() => router.push({ pathname: "/profile/rig", params: { photo: "library" } })} testID="rigs-choose-photo">
                <Icon name="layers" size={15} color={colors.ink} /><Text style={s.photoBtnText}>Choose photo</Text>
              </Pressable>
            </View>
            <Text style={[s.mutedSm, { textAlign: "center", marginTop: 10 }]}>No photo? We'll use a badge like the one above.</Text>
          </View>
        </>
      ) : null}
      {rigs.map((r) => (
        <Pressable key={r.id} style={[s.card, s.rigRow, r.is_default && s.cardOn]} onPress={() => router.push({ pathname: "/profile/rig", params: { id: String(r.id) } })}
          onLongPress={() => more(r)} accessibilityRole="button" accessibilityHint="Long-press for Make active, Duplicate and Delete" testID={`rig-${r.id}`}>
          <RigAvatar name={r.name} photo={r.photo} blurhash={r.blurhash} size={56} style={{ borderRadius: 14 }} />
          <View style={{ flex: 1, minWidth: 0 }}>
            <View style={{ flexDirection: "row", alignItems: "center", gap: 8 }}>
              <Text style={s.name} numberOfLines={1}>{r.name}</Text>
              {r.is_default ? <Text style={s.pill}>ACTIVE</Text> : null}
            </View>
            <Text style={s.gear} numberOfLines={1}>{rigSubtitle(r)}</Text>
            <Text style={s.mutedSm}>{r.computed.image_scale_arcsec_px.toFixed(2)}″/px · {fovText(r.computed)}</Text>
          </View>
          <Icon name="chev" size={16} color={colors.ink3} />
        </Pressable>
      ))}
      {rigs.length ? <Text style={[s.mutedSm, { marginTop: 10 }]}>Tap a rig to edit. Long-press → <Text style={{ color: colors.ink, fontFamily: font.b }}>Make active</Text> to switch your avatar.</Text> : null}
      <Text style={[s.section, { marginTop: 22 }]}>My ASIAIR</Text>
      <View style={s.card}>
        <Text style={s.name}>{a.pairedHost ? `Paired · ${a.pairedHost}` : "Not paired yet"}</Text>
        <Text style={s.muted}>{a.drive ? `Drive · ${a.drive}` : "Connect once and Star Party picks the drive with the newest frames."}</Text>
        {a.timeNotice ? <Text style={s.muted} testID="party-start-unknown">{a.timeNotice}</Text> : null}
        {presentDrives(a.shares || []).map((drive) => (
          <Pressable key={drive.id} onPress={() => asiair.chooseDrive(drive.share)} testID={`drive-${drive.id}`}><Text style={s.link}>{drive.share === a.drive ? "✓ " : ""}{drive.label}</Text></Pressable>
        ))}
        {a.folderChoice?.length ? a.folderChoice.map((name) => (
          <Pressable key={name} onPress={() => asiair.chooseFolder(name)}><Text style={s.link}>{name}</Text></Pressable>
        )) : null}
        <Text style={s.muted}>Send to ASIAIR only ever writes to this device, into StarParty/… It never overwrites or deletes your files.</Text>
        {a.pairedHost ? <Pressable onPress={() => asiair.forgetPairedAsiair()}><Text style={s.link}>Forget this ASIAIR</Text></Pressable> : null}
      </View>
      {error ? <Text style={s.err}>{error}</Text> : null}
      <Pressable onPress={async () => { await signOut(); router.replace("/login"); }} testID="sign-out" style={{ marginTop: 18 }}>
        <Text style={s.link}>Sign Out</Text>
      </Pressable>
    </ScrollView>
  );
}

function Stat({ v, l }: { v: string; l: string }) {
  return (
    <View style={s.stat}>
      <Text style={s.statV}>{v}</Text>
      <Text style={s.statL}>{l}</Text>
    </View>
  );
}

const s = themedSheet(() => ({
  screen: { flex: 1, backgroundColor: "transparent", padding: 16 },
  title: { color: colors.ink, fontSize: 28, fontFamily: font.b, marginBottom: 8 },
  head: { flexDirection: "row", alignItems: "center", justifyContent: "space-between", marginTop: 6 },
  section: { color: colors.ink, fontSize: 20, fontFamily: font.b },
  add: { minHeight: 44, borderRadius: 22, backgroundColor: colors.amber, paddingHorizontal: 16, alignItems: "center", justifyContent: "center" },
  addText: { color: colors.amberInk, fontFamily: font.b },
  muted: { fontFamily: font.r, color: colors.muted, marginTop: 6, lineHeight: 20 },
  empty: { borderWidth: 1, borderStyle: "dashed", borderColor: colors.line, borderRadius: 14, padding: 20, marginTop: 12 },
  emptyTitle: { color: colors.ink, fontSize: 18, fontFamily: font.b },
  card: { backgroundColor: colors.glass2, borderColor: colors.line, borderWidth: 1, borderRadius: 16, padding: 14, marginTop: 12 },
  // CDS 75b2656 must-fix 5: active rig = 1.5 pt acc border + acc 7 % fill (pri stays for the single primary).
  cardOn: { borderColor: colors.acc, borderWidth: 1.5, backgroundColor: "rgba(61,130,115,0.07)" },
  rowBetween: { flexDirection: "row", justifyContent: "space-between", alignItems: "center" },
  name: { color: colors.ink, fontSize: 17, fontFamily: font.b },
  meCard: { flexDirection: "row", alignItems: "center", gap: 14, marginBottom: 12 },
  camBadge: { position: "absolute", right: -2, bottom: -2, width: 30, height: 30, borderRadius: 15, backgroundColor: colors.pri, borderWidth: 2, borderColor: colors.bg, alignItems: "center", justifyContent: "center" },
  gear: { color: colors.ink, fontFamily: font.sb, fontSize: 14, marginTop: 2 },
  mutedSm: { fontFamily: font.r, color: colors.ink3, fontSize: 13, marginTop: 2 },
  addGhost: { backgroundColor: "transparent", borderWidth: 1, borderColor: colors.line2 },
  rigRow: { flexDirection: "row", alignItems: "center", gap: 12 },
  emptyCircle: { alignSelf: "center", width: 96, height: 96, borderRadius: 48, borderWidth: 1, borderStyle: "dashed", borderColor: "rgba(61,130,115,0.5)", backgroundColor: colors.accBg, alignItems: "center", justifyContent: "center", marginBottom: 12 },
  photoBtn: { flexDirection: "row", alignItems: "center", gap: 6, height: 44, paddingHorizontal: 14, borderRadius: 22, borderWidth: 1, borderColor: colors.line2, backgroundColor: colors.glass },
  photoBtnText: { color: colors.ink, fontFamily: font.sb, fontSize: 14 },
  pill: { color: colors.acc, borderColor: "rgba(61,130,115,0.5)", backgroundColor: colors.accBg, borderWidth: 1, borderRadius: 999, paddingHorizontal: 10, paddingVertical: 2, fontFamily: font.b, fontSize: 12, overflow: "hidden" },
  stats: { flexDirection: "row", gap: 6, marginTop: 10 },
  stat: { flex: 1, backgroundColor: colors.field, borderRadius: 14, padding: 8 , fontSize: 16},
  statV: { color: colors.ink, fontFamily: font.b, fontSize: 14 },
  statL: { fontFamily: font.r, color: colors.muted, fontSize: 11, marginTop: 2 },
  actions: { flexDirection: "row", gap: 18, marginTop: 6 },
  link: { color: colors.teal, fontFamily: font.sb, paddingVertical: 8 },
  err: { fontFamily: font.r, color: colors.rose, marginTop: 10 },
}));

export default withV5(Profile, { art: "app" });
