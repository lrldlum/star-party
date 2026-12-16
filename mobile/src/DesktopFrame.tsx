// The Windows right-hand column. The app frame (body and the stack card) does not
// scroll; this column does, so the live dashboard can reach the rows under the picture.
import type { ReactNode } from "react";
import { View } from "react-native";

export function DesktopContentFrame({ children }: { children: ReactNode }) {
  return (
    <View style={{ flex: 1, minHeight: 0, height: "100%", overflow: "hidden" }} testID="desktop-card">
      <View style={{ flex: 1, minHeight: 0, height: "100vh", maxHeight: "100vh", overflowY: "auto" }} testID="desktop-shell">
        {children}
      </View>
    </View>
  );
}
