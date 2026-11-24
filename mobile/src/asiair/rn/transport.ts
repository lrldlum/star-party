// The phone's TCP transport (react-native-tcp-socket; needs a dev build).
import { Platform } from "react-native";
import TcpSocket from "react-native-tcp-socket";
import type { Connector, Transport } from "../smb/transport";

/** The phone opens TCP sockets itself: direct ASIAIR access is always available (see transport.web.ts). */
export function directSmbUnavailable(): string | null {
  return null;
}

export const rnConnector: Connector = (host, port, timeoutMs) =>
  new Promise((resolve, reject) => {
    let settled = false;
    const sock = TcpSocket.createConnection(
      {
        host,
        port,
        // Android: bind to Wi-Fi so the ASIAIR hotspot (no internet) is used
        // for SMB even while cellular carries everything else.
        ...(Platform.OS === "android" ? { interface: "wifi" as const } : {}),
      },
      () => {
        settled = true;
        clearTimeout(timer);
        sock.setNoDelay(true);
        const closers: ((e?: Error) => void)[] = [];
        let lastErr: Error | undefined;
        sock.on("error", (e: Error) => { lastErr = e; });
        sock.on("close", () => closers.forEach((c) => c(lastErr)));
        const t: Transport = {
          write: (d) => { sock.write(d as any); },
          close: () => { sock.destroy(); },
          onData: (cb) => {
            sock.on("data", (b: any) => cb(typeof b === "string" ? new TextEncoder().encode(b) : new Uint8Array(b.buffer, b.byteOffset, b.length)));
          },
          onClose: (cb) => { closers.push(cb); },
        };
        resolve(t);
      },
    );
    const timer = setTimeout(() => {
      if (settled) return;
      settled = true;
      sock.destroy();
      reject(new Error(`timeout connecting to ${host}:${port}`));
    }, timeoutMs);
    sock.once("error", (e: Error) => {
      if (settled) return;
      settled = true;
      clearTimeout(timer);
      reject(e);
    });
  });
