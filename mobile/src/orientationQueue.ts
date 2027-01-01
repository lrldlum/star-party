export type OrientationKind = "PORTRAIT" | "LANDSCAPE";

/** Serialize orientation locks, skip repeats, and swallow native failures. */
export function createOrientationQueue(lock: (kind: OrientationKind) => Promise<void>) {
  let chain: Promise<void> = Promise.resolve();
  let current: OrientationKind | null = null;

  async function request(kind: OrientationKind): Promise<void> {
    const run = chain.then(async () => {
      if (current === kind) return;
      try {
        await lock(kind);
        current = kind;
      } catch {
        /* a failed lock must never throw into startup */
      }
    });
    chain = run.then(() => undefined, () => undefined);
    await run;
  }

  return {
    request,
    current: () => current,
    reset() {
      chain = Promise.resolve();
      current = null;
    },
  };
}
