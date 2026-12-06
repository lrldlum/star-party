// While the party socket is open, members, the stack and chat already arrive on it.
// Polling /api/parties, /me/rigs and /messages is the fallback for when that socket is closed.

/** True when the screen should poll. An open socket makes the poll redundant. */
export function shouldPoll(socketOpen: boolean): boolean {
  return !socketOpen;
}

/** Coalesce a burst of socket events into one reload. */
export function createReload(waitMs = 400) {
  let timer: ReturnType<typeof setTimeout> | null = null;
  return (fn: () => void) => {
    if (timer) clearTimeout(timer);
    timer = setTimeout(() => {
      timer = null;
      fn();
    }, waitMs);
  };
}
