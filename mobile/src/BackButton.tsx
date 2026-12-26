// One back control for every non-root screen. With history it pops (same as iOS swipe-back);
// opened by deep link or after a replace, with nothing to pop, it replaces to a sensible parent.
import { useRouter, type Href } from "expo-router";
import { Pressable, Text } from "react-native";
import { colors, font, glassPill } from "./theme";
import { Icon } from "./v5/ui";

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

/** Screens with no back control: the welcome / intro screen and the signed-in home. */
export const ROOT_ROUTES = new Set(["index", "(tabs)/tonight"]);

export function backFallback(routeName: string, params?: Params): Href {
  const f = BACK_FALLBACK[routeName];
  if (typeof f === "function") return f(params);
  return f ?? "/";
}

/** v5 Back: header form (icon + "Back"), or the 36 pt glass pill used over the Live View image. */
export function BackButton({ fallback, variant = "header" }: { fallback: Href; variant?: "header" | "pill" }) {
  const router = useRouter();
  const pill = variant === "pill";
  return (
    <Pressable
      accessibilityRole="button"
      accessibilityLabel="Back"
      hitSlop={pill ? 4 : 12}
      testID="header-back"
      onPress={() => (router.canGoBack() ? router.back() : router.replace(fallback))}
      style={pill
        ? [glassPill, { minHeight: 44, minWidth: 44, paddingLeft: 8, paddingRight: 12, flexDirection: "row", alignItems: "center", gap: 2 }]
        : { minHeight: 44, minWidth: 44, paddingRight: 12, paddingVertical: 4, flexDirection: "row", alignItems: "center", gap: 2 }}
    >
      <Icon name="back" size={20} color={colors.ink} />
      <Text style={{ color: colors.ink, fontSize: pill ? 15 : 17, fontFamily: font.sb }}>Back</Text>
    </Pressable>
  );
}
