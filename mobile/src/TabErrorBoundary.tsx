import { Component, type ErrorInfo, type ReactNode } from "react";
import { Pressable, Text, View } from "react-native";
import { phone } from "./phoneTokens";
import { font } from "./theme";

type Props = { children: ReactNode; name: string };
type State = { message: string };

/** Keep one tab's render error from killing the whole iOS process. */
export class TabErrorBoundary extends Component<Props, State> {
  state: State = { message: "" };

  static getDerivedStateFromError(error: unknown): State {
    return { message: error instanceof Error ? error.message : "This screen hit a problem." };
  }

  componentDidCatch(error: unknown, info: ErrorInfo): void {
    const detail = error instanceof Error ? error.stack || error.message : String(error);
    console.error(`[tab:${this.props.name}] ${detail}\n${info.componentStack || ""}`);
  }

  render() {
    if (!this.state.message) return this.props.children;
    return (
      <View style={{ flex: 1, alignItems: "center", justifyContent: "center", padding: 16, backgroundColor: phone.canvas }} testID={`tab-error-${this.props.name}`}>
        <Text style={{ color: phone.ink, fontFamily: font.b, fontSize: 16 }}>Could not open {this.props.name}</Text>
        <Text style={{ color: phone.muted, fontFamily: font.r, fontSize: 12, marginTop: 6, textAlign: "center" }}>{this.state.message}</Text>
        <Pressable onPress={() => this.setState({ message: "" })} style={{ marginTop: 12, height: 32, paddingHorizontal: 14, borderRadius: 16, backgroundColor: phone.amber, justifyContent: "center" }}>
          <Text style={{ color: phone.amberInk, fontFamily: font.b, fontSize: 12 }}>Try again</Text>
        </Pressable>
      </View>
    );
  }
}
