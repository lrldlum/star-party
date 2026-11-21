// Web build only: browsers cannot open TCP sockets, so QA builds reach an SMB server through a local
// WebSocket-to-TCP bridge (mobile/tools/smb-ws-bridge.mjs) named by EXPO_PUBLIC_SMB_BRIDGE. Without it the
// web app simply cannot reach an ASIAIR. The iPhone app uses transport.ts (react-native-tcp-socket).
import type { Connector, Transport } from "../smb/transport";

export const rnConnector: Connector = (host, port, timeoutMs) =>
  new Promise((resolve, reject) => {
    const bridge = process.env.EXPO_PUBLIC_SMB_BRIDGE;
    if (!bridge) {
      reject(new Error("The ASIAIR connection needs the Star Party iPhone app"));
      return;
    }
    const ws = new WebSocket(`${bridge.replace(/\/$/, "")}/?host=${encodeURIComponent(host)}&port=${port}`);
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
