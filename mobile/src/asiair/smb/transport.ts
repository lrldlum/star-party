// The only native piece: a TCP byte stream. Node tests use `net`; the phone
// uses react-native-tcp-socket (see transport-rn.ts). Everything above this
// (SMB2, discovery, listing, sync, upload queue) is plain TypeScript.

export interface Transport {
  write(data: Uint8Array): void;
  close(): void;
  onData(cb: (chunk: Uint8Array) => void): void;
  onClose(cb: (err?: Error) => void): void;
}

export type Connector = (host: string, port: number, timeoutMs: number) => Promise<Transport>;

/** True when something accepts a TCP connection on host:port. */
export async function probePort(connect: Connector, host: string, port: number, timeoutMs: number): Promise<boolean> {
  try {
    const t = await connect(host, port, timeoutMs);
    t.close();
    return true;
  } catch {
    return false;
  }
}
