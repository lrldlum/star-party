// Node TCP transport, used by the tests against a local Samba server.
import * as net from "node:net";
import type { Connector, Transport } from "./transport";

export const nodeConnector: Connector = (host, port, timeoutMs) =>
  new Promise((resolve, reject) => {
    const sock = net.createConnection({ host, port });
    const timer = setTimeout(() => {
      sock.destroy();
      reject(new Error(`timeout connecting to ${host}:${port}`));
    }, timeoutMs);
    sock.once("error", (err) => {
      clearTimeout(timer);
      reject(err);
    });
    sock.once("connect", () => {
      clearTimeout(timer);
      sock.setNoDelay(true);
      const closers: ((e?: Error) => void)[] = [];
      let lastErr: Error | undefined;
      sock.on("error", (e) => { lastErr = e; });
      sock.on("close", () => closers.forEach((c) => c(lastErr)));
      const t: Transport = {
        write: (d) => { sock.write(d); },
        close: () => { sock.destroy(); },
        onData: (cb) => { sock.on("data", (b: Buffer) => cb(new Uint8Array(b.buffer, b.byteOffset, b.length))); },
        onClose: (cb) => { closers.push(cb); },
      };
      resolve(t);
    });
  });
