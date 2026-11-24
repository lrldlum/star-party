// Web / Mac Launcher build: browsers cannot open raw TCP sockets, so the local
// Mac launcher (or QA smb-ws-bridge.mjs) exposes a localhost WebSocket-to-TCP
// bridge configured via EXPO_PUBLIC_SMB_BRIDGE ("same-origin" or ws://127.0.0.1:<port>).
// The iPhone app uses transport.ts (react-native-tcp-socket).
// QA B1 (ff06f8f): with no build-time bridge, the Mac launcher's injected runtime config (launcherConfig) turns on its
// same-origin /smb-bridge; the FastAPI-hosted web app has no bridge and says so before any scan.
import type { Connector, Transport } from "../smb/transport";
import { launcherConfig } from "../../serverConfig";

export const NO_DIRECT_SMB_ON_WEB =
  "Direct local ASIAIR scanning requires the iPhone app or the Mac launcher (StarParty-Mac.zip).";

export function resolveSmbBridgeUrl(
  envBridge: string | undefined = process.env.EXPO_PUBLIC_SMB_BRIDGE,
  loc: { protocol?: string; host?: string } | undefined = (globalThis as any).window?.location,
  g: any = globalThis,
): string | null {
  let b = (envBridge ?? "").trim();
  if (!b) b = launcherConfig(g)?.smbBridge ?? "";
  if (!b) return null;
  if (b === "same-origin") {
    if (!loc?.host) return null;
    const proto = loc.protocol === "https:" ? "wss:" : "ws:";
    return `${proto}//${loc.host}/smb-bridge`;
  }
  return b.replace(/\/$/, "");
}

/** Why this build cannot reach an ASIAIR directly (null = it can). The phone build's transport.ts returns null. */
export function directSmbUnavailable(): string | null {
  return resolveSmbBridgeUrl() ? null : NO_DIRECT_SMB_ON_WEB;
}

export const rnConnector: Connector = (host, port, timeoutMs) =>
  new Promise((resolve, reject) => {
    const bridge = resolveSmbBridgeUrl();
    if (!bridge) {
      reject(new Error(NO_DIRECT_SMB_ON_WEB));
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
