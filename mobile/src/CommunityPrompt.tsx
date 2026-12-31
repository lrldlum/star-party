import { Modal, Pressable, Text, View } from "react-native";
import { LANDSCAPE_MODAL_ORIENTATIONS } from "./modalOrientations";
import { writeCommunityDraft } from "./communityFeed";
import { phone } from "./phoneTokens";
import { font } from "./theme";
import { themedSheet } from "./themedStyles";

export function CommunityPrompt({
  visible, partyId, partyName, target, onClose,
}: {
  visible: boolean;
  partyId: number;
  partyName: string;
  target: string;
  onClose: () => void;
}) {
  return (
    <Modal visible={visible} transparent animationType="fade" onRequestClose={onClose} supportedOrientations={[...LANDSCAPE_MODAL_ORIENTATIONS, "portrait"]}>
      <View style={styles.scrim}>
        <View style={styles.card} testID="community-post-prompt">
          <Text style={styles.title}>Post to Community?</Text>
          <Text style={styles.body}>Optional. This batch saves a local draft only. The public feed is not live yet.</Text>
          <View style={styles.row}>
            <Pressable onPress={onClose} style={styles.btn} testID="community-post-skip"><Text style={styles.skip}>Not now</Text></Pressable>
            <Pressable
              onPress={() => {
                writeCommunityDraft({ partyId, partyName, target, createdAt: new Date().toISOString() });
                onClose();
              }}
              style={styles.btn}
              testID="community-post-save"
            >
              <Text style={styles.save}>Save draft</Text>
            </Pressable>
          </View>
        </View>
      </View>
    </Modal>
  );
}

const styles = themedSheet(() => ({
  scrim: { flex: 1, backgroundColor: "rgba(0,0,0,0.45)", justifyContent: "center", alignItems: "center", padding: 24 },
  card: { width: 320, backgroundColor: phone.surface, borderRadius: 14, padding: 16, gap: 10, borderWidth: 1, borderColor: phone.line },
  title: { color: phone.ink, fontFamily: font.b, fontSize: 18 },
  body: { color: phone.muted, fontFamily: font.r, fontSize: 13 },
  row: { flexDirection: "row", justifyContent: "flex-end", gap: 8 },
  btn: { minHeight: 44, paddingHorizontal: 10, justifyContent: "center" },
  skip: { color: phone.muted, fontFamily: font.sb, fontSize: 14 },
  save: { color: phone.teal, fontFamily: font.b, fontSize: 14 },
}));
