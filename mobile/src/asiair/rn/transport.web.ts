// Web / Mac Launcher build: browsers cannot open raw TCP sockets, so the local
// Mac launcher (or QA smb-ws-bridge.mjs) exposes a localhost WebSocket-to-TCP
// bridge configured via EXPO_PUBLIC_SMB_BRIDGE ("same-origin" or ws://127.0.0.1:<port>).
// The iPhone app uses transport.ts (react-native-tcp-socket).
import type { Connector, Transport } from "../smb/transport";

export function resolveSmbBridgeUrl(
  envBridge: string | undefined = process.env.EXPO_PUBLIC_SMB_BRIDGE,
  loc: { protocol?: string; host?: string } | undefined = (globalThis as any).window?.location,
): string | null {
  const b = (envBridge ?? "").trim();
  if (!b) return null;
  if (b === "same-origin") {
    if (!loc?.host) return null;
    const proto = loc.protocol === "https:" ? "wss:" : "ws:";
    return `${proto}//${loc.host}/smb-bridge`;
  }
  return b.replace(/\/$/, "");
}

export const rnConnector: Connector = (host, port, timeoutMs) =>
  new Promise((resolve, reject) => {
    const bridge = resolveSmbBridgeUrl();
    if (!bridge) {
      reject(new Error("The ASIAIR connection needs the Star Party Mac Launcher or iPhone app"));
      return;
    }
    const ws = new WebSocket(`${bridge}/?host=${encodeURIComponent(host)}&port=${port}`);
    ws.binaryType = "arraybuffer";
    let settled = false;
    const timer = setTimeout(() => {
      if (settled) return;
      settled = true;
      ws.close();
      reject(new Error(`timeout connecting to ${host}:${port}`));
    }, timeoutMs);
    const dataCbs: ((b: Uint8Array) => void)[] = [];
    const closeCbs: ((e?: Error) => void)[] = [];
    ws.onmessage = (ev) => {
      if (typeof ev.data === "string") {
        if (ev.data === "open" && !settled) {
          settled = true;
          clearTimeout(timer);
          const t: Transport = {
            write: (d) => ws.send(d),
            close: () => ws.close(),
            onData: (cb) => { dataCbs.push(cb); },
            onClose: (cb) => { closeCbs.push(cb); },
          };
          resolve(t);
        } else if (ev.data.startsWith("error:") && !settled) {
          settled = true;
          clearTimeout(timer);
          reject(new Error(ev.data.slice(6)));
        }
        return;
      }
      const b = new Uint8Array(ev.data as ArrayBuffer);
      dataCbs.forEach((cb) => cb(b));
    };
    ws.onclose = () => {
      if (!settled) {
        settled = true;
        clearTimeout(timer);
        reject(new Error(`could not reach ${host}:${port}`));
      }
      closeCbs.forEach((c) => c());
    };
  });
