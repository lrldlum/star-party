/** A composed chat message's client id: the same text keeps its id until sent; new text gets a new one. */
export function chatDraftId(prev: { body: string; id: string } | null, body: string, rand: () => string = randomId) {
  return prev && prev.body === body ? prev : { body, id: rand() };
}

function randomId(): string {
  const c: any = (globalThis as any).crypto;
  if (c?.randomUUID) return c.randomUUID();
  return `${Date.now().toString(36)}-${Math.random().toString(36).slice(2, 12)}-${Math.random().toString(36).slice(2, 12)}`;
}
