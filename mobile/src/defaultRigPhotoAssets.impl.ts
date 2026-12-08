// Image requires for the layout B default rig pictures (our own generated stills).
// Metro redirects this module to defaultRigPhotoAssets.stub.ts on web and when
// EXPO_PUBLIC_DEFAULT_RIG_PHOTO is not "1". The flag stays preview-only until
// Justin OKs it for a public release.
import type { DefaultPhotoSlot } from "./defaultRigPhoto";

export const sources: Record<DefaultPhotoSlot, number> = {
  profile_112: require("../assets/test-only/default-rig-b/rig_default_B_own_profile_112.png"),
  card_64: require("../assets/test-only/default-rig-b/rig_default_B_own_rigcard_64_rounded14.png"),
  switcher_44: require("../assets/test-only/default-rig-b/rig_default_B_own_switcher_44.png"),
  header_36: require("../assets/test-only/default-rig-b/rig_default_B_own_header_36.png"),
  stack_32: require("../assets/test-only/default-rig-b/rig_default_B_own_stack_32.png"),
};
