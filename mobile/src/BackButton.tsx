// One back control for every non-root screen. With history it pops (same as iOS swipe-back);
// opened by deep link or after a replace, with nothing to pop, it replaces to a sensible parent.
import { useRouter, type Href } from "expo-router";
import { Pressable, Text } from "react-native";
import { colors } from "./theme";

type Params = Record<string, unknown> | undefined;
const partyOf = (params: Params): Href | null => {
  const id = params?.party;
  return typeof id === "string" && /^\d+$/.test(id) ? (`/party/${id}` as Href) : null;
};

// Route name (as the Stack sees it) -> where Back goes when there is no history.
// /party is the party list (it no longer redirects), so a party room falls back to the list.
export const BACK_FALLBACK: Record<string, Href | ((params: Params) => Href)> = {
  login: "/",
  signup: "/",
  "(tabs)/capture": "/(tabs)/tonight",
  "party/index": "/(tabs)/tonight",
  "party/[id]": "/party",
  "party/vote": "/party",
  library: "/party",
  "party/join": "/party",
  master: (p) => partyOf(p) ?? "/party",
  sky: (p) => partyOf(p) ?? "/(tabs)/tonight",
  "profile/index": "/(tabs)/tonight",
  "profile/rig": "/profile",
  asiair: "/(tabs)/tonight",
  "+not-found": "/",
  // nested ASIAIR stack
  index: (p) => partyOf(p) ?? "/(tabs)/tonight",
  subs: "/asiair",
  transfer: "/asiair",
};

/** Screens with no back control: the welcome screen and the signed-in home. */
export const ROOT_ROUTES = new Set(["index", "(tabs)/tonight"]);

export function backFallback(routeName: string, params?: Params): Href {
  const f = BACK_FALLBACK[routeName];
  if (typeof f === "function") return f(params);
  return f ?? "/";
}

export function BackButton({ fallback }: { fallback: Href }) {
  const router = useRouter();
  return (
    <Pressable
      accessibilityRole="button"
      accessibilityLabel="Back"
      hitSlop={12}
      testID="header-back"
      onPress={() => (router.canGoBack() ? router.back() : router.replace(fallback))}
      style={{ paddingRight: 12, paddingVertical: 4 }}
    >
      <Text style={{ color: colors.ink, fontSize: 17 }}>‹ Back</Text>
    </Pressable>
  );
}
