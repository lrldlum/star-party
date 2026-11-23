// One ASIAIR connection: an SMB session plus cached tree connects, with a
// single transparent reconnect when the hotspot drops and comes back.

import { ConnectOptions, SmbClient, SmbError, SmbLinkError, SmbTree } from "./smb/client";
import type { Connector } from "./smb/transport";
import { ASIAIR_SHARES } from "./names";

export class AsiairConnection {
  host: string;
  port: number;
  private connector: Connector;
  private opts: ConnectOptions;
  private client: SmbClient | null = null;
  private trees = new Map<string, SmbTree>();
  private connecting: Promise<SmbClient> | null = null;

  constructor(connector: Connector, host: string, port = 445, opts: ConnectOptions = {}) {
    this.connector = connector;
    this.host = host;
    this.port = port;
    this.opts = opts;
  }

  async smb(): Promise<SmbClient> {
    if (this.client && !this.client.isClosed) return this.client;
    if (!this.connecting) {
      this.trees.clear();
      this.connecting = SmbClient.connect(this.connector, this.host, this.port, this.opts).finally(() => {
        this.connecting = null;
      });
    }
    this.client = await this.connecting;
    return this.client;
  }

  async tree(share: string): Promise<SmbTree> {
    const c = await this.smb();
    let t = this.trees.get(share);
    if (!t || t.client !== c) {
      t = await c.treeConnect(share);
      this.trees.set(share, t);
    }
    return t;
  }

  /** Run fn against a share; on a dropped connection reconnect once and retry. */
  async withTree<T>(share: string, fn: (t: SmbTree) => Promise<T>): Promise<T> {
    try {
      return await fn(await this.tree(share));
    } catch (e) {
      // Only a dropped link is retried; an SMB answer or our own abort is final.
      if (!(e instanceof SmbLinkError)) throw e;
      this.drop();
      return fn(await this.tree(share));
    }
  }

  /** Which of the known ASIAIR share names this server offers. */
  async shares(names: string[] = ASIAIR_SHARES): Promise<string[]> {
    const found: string[] = [];
    for (const name of names) {
      try {
        await this.tree(name);
        found.push(name);
      } catch (e) {
        if (!(e instanceof SmbError)) throw e;
      }
    }
    return found;
  }

  /** A second, independent SMB connection to the same ASIAIR (QA 263bb4b P2-1: the live watch lists the Light folder on
   * it while calibration is being read on this one, so the listing is not queued behind megabytes of READ answers). */
  sibling(): AsiairConnection {
    return new AsiairConnection(this.connector, this.host, this.port, this.opts);
  }

  drop() {
    this.client?.close();
    this.client = null;
    this.trees.clear();
  }

  async close() {
    const c = this.client;
    if (c && !c.isClosed) {
      for (const t of this.trees.values()) await t.disconnect();
      await c.logoff();
    }
    this.drop();
  }
}
