import { Component, type ErrorInfo, type ReactNode } from "react";
import { Pressable, Text, View } from "react-native";
import { phone } from "./phoneTokens";
import { font } from "./theme";
import { logRootError, rootErrorMessage } from "./rootError";

export { logRootError, rootErrorMessage } from "./rootError";

type Props = { children: ReactNode };
type State = { message: string };

/** Catch a render crash and show a readable screen instead of the blank navy canvas. */
export class RootErrorBoundary extends Component<Props, State> {
  state: State = { message: "" };

  static getDerivedStateFromError(error: unknown): State {
    return { message: rootErrorMessage(error) };
  }

  componentDidCatch(error: unknown, info: ErrorInfo): void {
    logRootError(error, info);
  }

  render() {
    if (!this.state.message) return this.props.children;
    return (
      <View style={{ flex: 1, alignItems: "center", justifyContent: "center", padding: 24, backgroundColor: phone.canvas }} testID="root-error">
        <Text style={{ color: phone.ink, fontFamily: font.b, fontSize: 20, textAlign: "center" }}>Could not open Star Party</Text>
        <Text style={{ color: phone.muted, fontFamily: font.r, fontSize: 14, marginTop: 8, textAlign: "center" }}>{this.state.message}</Text>
        <Pressable
          onPress={() => this.setState({ message: "" })}
          accessibilityRole="button"
          accessibilityLabel="Retry"
          testID="root-error-retry"
          style={{ marginTop: 16, minHeight: 44, paddingHorizontal: 18, borderRadius: 16, backgroundColor: phone.amber, justifyContent: "center" }}
        >
          <Text style={{ color: phone.amberInk, fontFamily: font.b, fontSize: 15 }}>Retry</Text>
        </Pressable>
      </View>
    );
  }
}
