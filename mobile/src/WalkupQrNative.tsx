import { Modal, Pressable, ScrollView, StyleSheet, Text, View } from "react-native";
import { qrModules } from "./qrSvg";
import { WALKUP_QR_COPY, WALKUP_QR_FULLSCREEN, WALKUP_QR_HINT, WALKUP_QR_LABEL, WALKUP_QR_ROTATE } from "./walkupQr";
import { colors, font } from "./theme";
import { themedSheet } from "./themedStyles";
import { LANDSCAPE_MODAL_ORIENTATIONS } from "./modalOrientations";

export function WalkupQrNative({
  open, url, targetName, night, revoked, fullscreen, onClose, onCopy, onRotate, onToggleFullscreen,
}: {
  open: boolean;
  url: string;
  targetName?: string | null;
  night?: boolean;
  revoked?: boolean;
  fullscreen?: boolean;
  onClose: () => void;
  onCopy?: () => void;
  onRotate?: () => void;
  onToggleFullscreen?: () => void;
}) {
  let modules: boolean[][] = [];
  if (url && !revoked) {
    try { modules = qrModules(url); } catch { modules = []; }
  }
  const size = fullscreen ? 280 : 220;
  const cell = modules.length ? size / (modules.length + 8) : 0;
  const ink = night ? "#5a0000" : "#000000";
  const paper = night ? "#fff5f5" : "#ffffff";
  return (
    <Modal visible={open} animationType="slide" transparent onRequestClose={onClose} supportedOrientations={[...LANDSCAPE_MODAL_ORIENTATIONS]}>
      <View style={[styles.layer, fullscreen && styles.full]} testID="walkup-qr-modal">
        <View style={[styles.card, night && styles.night, fullscreen && styles.fullCard]} testID="walkup-qr-card">
          <ScrollView contentContainerStyle={{ gap: 10, alignItems: "center" }}>
            <Text style={[styles.kicker, night && styles.nightText]}>{WALKUP_QR_LABEL}</Text>
            <Text style={[styles.title, night && styles.nightText]}>{(targetName || "Star Party").trim() || "Star Party"}</Text>
            <Text style={[styles.hint, night && styles.nightMuted]} testID="walkup-qr-hint">{WALKUP_QR_HINT}</Text>
            {revoked || !url ? (
              <Text style={[styles.hint, night && styles.nightMuted]} testID="walkup-qr-revoked">This spectator link is no longer available. Create a new link to show a QR code.</Text>
            ) : (
              <View style={{ backgroundColor: paper, padding: cell * 4 }} testID="walkup-qr-svg">
                {modules.map((row, y) => (
                  <View key={y} style={{ flexDirection: "row" }}>
                    {row.map((dark, x) => (
                      <View key={x} style={{ width: cell, height: cell, backgroundColor: dark ? ink : paper }} />
                    ))}
                  </View>
                ))}
              </View>
            )}
            <Text style={[styles.url, night && styles.nightMuted]} testID="walkup-qr-url">{revoked ? "" : url}</Text>
            <Pressable style={styles.btn} onPress={onCopy} testID="walkup-qr-copy"><Text style={styles.btnText}>{WALKUP_QR_COPY}</Text></Pressable>
            <Pressable style={styles.btn} onPress={onToggleFullscreen} testID="walkup-qr-fullscreen"><Text style={styles.btnText}>{fullscreen ? "Exit fullscreen" : WALKUP_QR_FULLSCREEN}</Text></Pressable>
            {onRotate ? <Pressable style={styles.btn} onPress={onRotate} testID="walkup-qr-rotate"><Text style={styles.btnText}>{WALKUP_QR_ROTATE}</Text></Pressable> : null}
            <Pressable style={styles.btn} onPress={onClose} testID="walkup-qr-close"><Text style={styles.btnText}>Close</Text></Pressable>
          </ScrollView>
        </View>
      </View>
    </Modal>
  );
}

const styles = themedSheet(() => ({
  layer: { flex: 1, backgroundColor: "rgba(0,0,0,0.72)", justifyContent: "center", padding: 16, zIndex: 40 },
  full: { backgroundColor: "#000" },
  card: { backgroundColor: colors.surf, borderRadius: 16, borderWidth: 1, borderColor: colors.line, padding: 16, maxHeight: "92%" },
  fullCard: { backgroundColor: "#000", borderColor: "#5a0000" },
  night: { backgroundColor: "#120000", borderColor: "#5a0000" },
  kicker: { color: colors.acc, letterSpacing: 1.4, fontSize: 12, fontFamily: font.b },
  title: { color: colors.ink, fontSize: 22, fontFamily: font.b, textAlign: "center" },
  hint: { color: colors.ink2, fontFamily: font.r, textAlign: "center" },
  url: { color: colors.ink3, fontSize: 12, fontFamily: font.r, textAlign: "center" },
  nightText: { color: "#FF0000" },
  nightMuted: { color: "#C40000" },
  btn: { minHeight: 44, paddingHorizontal: 14, borderRadius: 10, borderWidth: 1, borderColor: colors.acc, justifyContent: "center" },
  btnText: { color: colors.acc, fontFamily: font.sb },
}));
