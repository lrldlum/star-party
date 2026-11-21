// Key-value storage that never loses a session to a flaky keychain.
// Order: in-memory cache, then the secure store (iOS keychain), then a plain file fallback.
// Writes never throw: once the server has handed back a token, the app keeps it in memory at least.

export type KV = {
  get(key: string): Promise<string | null>;
  set(key: string, value: string): Promise<void>;
  del(key: string): Promise<void>;
};

export type RobustStore = {
  read(key: string): Promise<string | null>;
  write(key: string, value: string | null): Promise<void>;
  /** For tests and diagnostics: where the last write of a key landed. */
  lastWrite(key: string): "secure" | "file" | "memory" | "cleared" | undefined;
  /** For diagnostics: which layer the last read of a key was answered from. */
  lastRead(key: string): "memory" | "secure" | "file" | "none" | undefined;
};

type Logger = (msg: string) => void;

async function attempt<T>(fn: () => Promise<T>): Promise<{ ok: true; value: T } | { ok: false; error: unknown }> {
  try {
    return { ok: true, value: await fn() };
  } catch (error) {
    return { ok: false, error };
  }
}

export function createRobustStore(secure: KV | null, file: KV | null, log: Logger = () => {}): RobustStore {
  // undefined = not looked up yet; null = known empty (cleared or nothing stored).
  const cache = new Map<string, string | null>();
  const where = new Map<string, "secure" | "file" | "memory" | "cleared">();
  const readFrom = new Map<string, "memory" | "secure" | "file" | "none">();

  async function readBackend(kv: KV | null, key: string, name: string) {
    if (!kv) return null;
    const r = await attempt(() => kv.get(key));
    if (!r.ok) {
      log(`${name} read failed for ${key}: ${String((r as any).error?.message ?? (r as any).error)}`);
      return null;
    }
    return typeof r.value === "string" && r.value.length ? r.value : null;
  }

  async function writeSecure(key: string, value: string): Promise<boolean> {
    if (!secure) return false;
    let r = await attempt(() => secure.set(key, value));
    if (!r.ok) {
      // A stale item (another build's keychain attributes) can block the write: delete it and retry once.
      log(`secure write failed for ${key}; deleting and retrying`);
      await attempt(() => secure.del(key));
      r = await attempt(() => secure.set(key, value));
      if (!r.ok) return false;
    }
    // Trust but verify: a write that "succeeds" but cannot be read back is as good as a failure.
    return (await readBackend(secure, key, "secure")) === value;
  }

  return {
    async read(key) {
      if (cache.has(key)) {
        readFrom.set(key, cache.get(key) == null ? "none" : "memory");
        return cache.get(key) ?? null;
      }
      const fromSecure = await readBackend(secure, key, "secure");
      const value = fromSecure ?? (await readBackend(file, key, "file"));
      readFrom.set(key, fromSecure != null ? "secure" : value != null ? "file" : "none");
      // Only cache a hit: a miss is re-checked next time (a write may land from another path).
      if (value != null) cache.set(key, value);
      return value;
    },
    async write(key, value) {
      cache.set(key, value);
      if (value == null) {
        where.set(key, "cleared");
        if (secure) await attempt(() => secure.del(key));
        if (file) await attempt(() => file.del(key));
        return;
      }
      if (await writeSecure(key, value)) {
        where.set(key, "secure");
        // Drop any older fallback copy so a later read can't resurrect a stale value.
        if (file) await attempt(() => file.del(key));
        return;
      }
      if (file) {
        const r = await attempt(() => file.set(key, value));
        if (r.ok && (await readBackend(file, key, "file")) === value) {
          where.set(key, "file");
          log(`stored ${key} in the file fallback`);
          return;
        }
      }
      where.set(key, "memory");
      log(`could not persist ${key}; keeping it in memory for this session`);
    },
    lastWrite(key) {
      return where.get(key);
    },
    lastRead(key) {
      return readFrom.get(key);
    },
  };
}
