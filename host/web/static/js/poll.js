export const POLL_OK_MS = 2000;
export const POLL_BACKOFF_MS = 10000;

export function nextDelay(ok) {
  return ok ? POLL_OK_MS : POLL_BACKOFF_MS;
}

/** A sign-in bumps this so a slow first 401 cannot paint the login card again. */
export function createGeneration() {
  let generation = 0;
  return {
    current() {
      return generation;
    },
    bump() {
      generation += 1;
      return generation;
    },
    stale(ticket) {
      return ticket !== generation;
    },
  };
}
