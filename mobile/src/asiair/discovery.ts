// Find the ASIAIR from the phone.
//
// Order: a typed address first (the user asked for it), then the hotspot
// gateway 10.0.0.1 when the Wi-Fi name starts with ASIAIR_, then Bonjour
// (_smb._tcp) and asiair.local, then the gateway anyway (iOS often hides the
// SSID), then a /24 sweep of port 445. A host only counts once an SMB guest
// login succeeds and at least one ASIAIR share name answers, so a NAS or PC
// on the same Wi-Fi is never mistaken for the ASIAIR.

import { AsiairConnection } from "./connection";
import { ASIAIR_SHARES } from "./names";
import type { ConnectOptions } from "./smb/client";
import { Connector, probePort } from "./smb/transport";

export const ASIAIR_GATEWAY = "10.0.0.1";
export const ASIAIR_SSID = /^ASIAIR[_-]?/i;

export type DiscoveryMethod = "manual" | "hotspot" | "bonjour" | "mdns" | "gateway" | "subnet";
export type DiscoveryStep = { method: DiscoveryMethod; host: string; ok: boolean; detail: string };
export type FoundAsiair = { host: string; port: number; via: DiscoveryMethod; shares: string[]; dialect: number; guest: boolean; connection: AsiairConnection };

export type DiscoveryEnv = {
  connector: Connector;
  port?: number;
  ssid?: string | null;
  gateway?: string;
  localIp?: string | null;
  bonjour?: (timeoutMs: number) => Promise<{ host: string; port?: number; name?: string }[]>;
  mdnsNames?: string[];
  manualHost?: string | null;
  /** Only try the typed address (one quick probe), nothing else. */
  manualOnly?: boolean;
  probeTimeoutMs?: number;
  subnetConcurrency?: number;
  subnet?: boolean;
  shareNames?: string[];
  smb?: ConnectOptions;
  onStep?: (step: DiscoveryStep) => void;
  signal?: { aborted: boolean };
};

export function isAsiairSsid(ssid?: string | null): boolean {
  return !!ssid && ASIAIR_SSID.test(ssid);
}

const ip4 = (s: string | null | undefined) => {
  const m = String(s ?? "").match(/^(\d+)\.(\d+)\.(\d+)\.(\d+)(?::\d+)?$/);
  return m ? m.slice(1, 5).map(Number) : null;
};

/**
 * Quick "are we even on the ASIAIR's network?" check before any SMB probe (each probe can wait seconds).
 * Returns a plain sentence to show, or null to go ahead. Only blocks on clear evidence: no Wi-Fi at all
 * (cellular / none), or a typed ASIAIR address outside the phone's Wi-Fi subnet.
 */
export function asiairNetworkProblem(net: { type?: string | null; ipAddress?: string | null; subnet?: string | null; ssid?: string | null } | null,
                                     manualHost?: string | null): string | null {
  if (!net) return null;
  if (net.type === "none") return "Your phone has no network. Join the ASIAIR's Wi-Fi (ASIAIR_…) or the Wi-Fi the ASIAIR is on, then tap Find again.";
  if (net.type === "cellular") return "Your phone is on cellular, not Wi-Fi. Join the ASIAIR's Wi-Fi (ASIAIR_…) or the Wi-Fi the ASIAIR is on, then tap Find again.";
  const host = ip4(manualHost), me = ip4(net.ipAddress);
  if (net.type === "wifi" && host && me && host[0] !== 127) {
    const mask = ip4(net.subnet) ?? [255, 255, 255, 0];
    if (host.some((v, i) => (v & mask[i]) !== (me[i] & mask[i]))) {
      return `The ASIAIR address ${manualHost} is not on this Wi-Fi${net.ssid ? ` (${net.ssid})` : ""}: your phone is ${net.ipAddress}. ` +
        "Join the ASIAIR's Wi-Fi or the network it is on, or check the address.";
    }
  }
  return null;
}

export function subnetHosts(localIp: string): string[] {
  const m = localIp.match(/^(\d+)\.(\d+)\.(\d+)\.(\d+)$/);
  if (!m) return [];
  const base = `${m[1]}.${m[2]}.${m[3]}.`;
  const self = Number(m[4]);
  const out: string[] = [];
  // Low addresses first: routers and DHCP pools usually start there.
  for (let i = 1; i < 255; i++) if (i !== self) out.push(base + i);
  return out;
}

export async function verifyAsiair(env: DiscoveryEnv, host: string, port: number, via: DiscoveryMethod): Promise<FoundAsiair | null> {
  const step = (ok: boolean, detail: string) => env.onStep?.({ method: via, host, ok, detail });
  const conn = new AsiairConnection(env.connector, host, port, { timeoutMs: 6000, ...env.smb });
  try {
    const smb = await conn.smb();
    const shares = await conn.shares(env.shareNames ?? ASIAIR_SHARES);
    if (!shares.length) {
      step(false, "SMB answers, but no ASIAIR share (not an ASIAIR)");
      await conn.close();
      return null;
    }
    step(true, `ASIAIR shares: ${shares.join(", ")}`);
    return { host, port, via, shares, dialect: smb.dialect, guest: smb.isGuest || smb.isAnonymous, connection: conn };
  } catch (e) {
    step(false, `SMB login failed: ${(e as Error).message}`);
    conn.drop();
    return null;
  }
}

export async function discoverAsiair(env: DiscoveryEnv): Promise<{ found: FoundAsiair | null; steps: DiscoveryStep[] }> {
  const steps: DiscoveryStep[] = [];
  const user = env.onStep;
  const e: DiscoveryEnv = { ...env, onStep: (s) => { steps.push(s); user?.(s); } };
  const port = env.port ?? 445;
  const timeout = env.probeTimeoutMs ?? 1500;
  const gateway = env.gateway ?? ASIAIR_GATEWAY;
  const tried = new Set<string>();

  const attempt = async (host: string, via: DiscoveryMethod, p = port): Promise<FoundAsiair | null> => {
    const key = `${host}:${p}`;
    if (tried.has(key) || env.signal?.aborted) return null;
    tried.add(key);
    if (!(await probePort(env.connector, host, p, timeout))) {
      e.onStep!({ method: via, host, ok: false, detail: `nothing on port ${p}` });
      return null;
    }
    return verifyAsiair(e, host, p, via);
  };

  if (env.manualHost?.trim()) {
    const [h, p] = env.manualHost.trim().split(":");
    const r = await attempt(h, "manual", p ? Number(p) : port);
    if (r || env.manualOnly) return { found: r, steps };
  }
  if (isAsiairSsid(env.ssid)) {
    const r = await attempt(gateway, "hotspot");
    if (r) return { found: r, steps };
  }
  if (env.bonjour) {
    let services: { host: string; port?: number; name?: string }[] = [];
    try {
      services = await env.bonjour(3000);
    } catch (err) {
      e.onStep!({ method: "bonjour", host: "_smb._tcp", ok: false, detail: `Bonjour unavailable: ${(err as Error).message}` });
    }
    services.sort((a, b) => Number(/asiair/i.test(b.name ?? "")) - Number(/asiair/i.test(a.name ?? "")));
    if (!services.length) e.onStep!({ method: "bonjour", host: "_smb._tcp", ok: false, detail: "no SMB services advertised" });
    for (const s of services) {
      const r = await attempt(s.host, "bonjour", s.port ?? port);
      if (r) return { found: r, steps };
    }
  }
  for (const name of env.mdnsNames ?? ["asiair.local"]) {
    const r = await attempt(name, "mdns");
    if (r) return { found: r, steps };
  }
  {
    const r = await attempt(gateway, "gateway");
    if (r) return { found: r, steps };
  }
  if (env.subnet !== false && env.localIp) {
    const hosts = subnetHosts(env.localIp).filter((h) => !tried.has(`${h}:${port}`));
    const open: string[] = [];
    let i = 0;
    const workers = Array.from({ length: env.subnetConcurrency ?? 32 }, async () => {
      while (i < hosts.length && !env.signal?.aborted) {
        const h = hosts[i++];
        if (await probePort(env.connector, h, port, Math.min(timeout, 800))) open.push(h);
      }
    });
    await Promise.all(workers);
    if (!open.length) e.onStep!({ method: "subnet", host: `${env.localIp}/24`, ok: false, detail: `no host with port ${port} open` });
    for (const h of open) {
      tried.add(`${h}:${port}`);
      const r = await verifyAsiair(e, h, port, "subnet");
      if (r) return { found: r, steps };
    }
  }
  return { found: null, steps };
}
