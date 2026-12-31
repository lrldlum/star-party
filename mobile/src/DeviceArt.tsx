// Connect hero art, optimized from the designer PNGs at
// /cursor/stores/bot/starparty_connect_art/{asiair_box,network_share,smart_scope,generic_camera}.png
import { Image, View } from "react-native";

const ART = {
  asiair: require("../assets/connect/asiair_box.webp"),
  nas: require("../assets/connect/network_share.webp"),
  seestar: require("../assets/connect/smart_scope.webp"),
  camera: require("../assets/connect/generic_camera.webp"),
} as const;

export function DeviceArt({ kind }: { kind: keyof typeof ART; light?: boolean }) {
  return (
    <View style={{ width: "100%", height: "100%", alignItems: "center", justifyContent: "center" }} testID={`connect-art-${kind}`}>
      <Image source={ART[kind]} style={{ width: "92%", height: "92%" }} resizeMode="contain" />
    </View>
  );
}
