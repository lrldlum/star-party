// Pure party-room reconciliation (node-tested). The room shows the latest AUTHORITATIVE state, never an older one:
//  - every HTTP fetch and every WS event takes a tick of one logical clock;
//  - a GET /api/parties/{id} reply that started before a newer reply was applied is dropped (out-of-order replies);
//  - a WS `members` event replaces the member list atomically; a GET that started before that event keeps the
//    event's list (it cannot regress the members);
//  - the live preview never goes backwards: a reply carrying an older rendered version keeps the newer stack.
export type Member = { id: number; display_name: string; is_host: boolean; joined_at?: string | null };
export type RoomState = { data: any | null; clock: number; appliedFetch: number; membersAt: number };

export const initialRoom = (): RoomState => ({ data: null, clock: 0, appliedFetch: -1, membersAt: -1 });

export function beginFetch(st: RoomState): [RoomState, number] {
  const tick = st.clock + 1;
  return [{ ...st, clock: tick }, tick];
}

export function stackVersion(stack: any): number {
  if (!stack) return 0;
  return Number(stack.preview_version ?? stack.stack_version ?? 0) || 0;
}

/** Which stack a payload shows. The API sends `engine_stack_id` for a party engine stack and `target_id` for the
 * shared target stack (there is no `stack_id`). null = unknown, which is never "the same stack" as anything. */
export function stackIdentity(stack: any): string | null {
  if (!stack) return null;
  if (stack.engine_stack_id) return `engine:${stack.engine_stack_id}`;
  if (stack.target_id != null) return `target:${stack.target_id}`;
  return null;
}

/** QA B4: keep the on-screen stack only when the reply shows the SAME stack (same known identity, same party target)
 * at an older rendered version (an out-of-order reply). A cleared stack (null), a target change, a different or
 * unknown stack id is a new stack: take it, even when its version is lower (old v9 -> new v1). */
export function keepPreviousStack(prevParty: any, nextParty: any): boolean {
  const a = prevParty?.stack;
  const b = nextParty?.stack;
  if (!a || !b) return false;
  if ((prevParty?.target_id ?? null) !== (nextParty?.target_id ?? null)) return false;
  const ia = stackIdentity(a);
  const ib = stackIdentity(b);
  if (ia == null || ib == null || ia !== ib) return false;
  return stackVersion(b) < stackVersion(a);
}

export function applyPartyResponse(st: RoomState, tick: number, payload: any): RoomState {
  if (!payload || tick <= st.appliedFetch) return st;
  let data = payload;
  const prev = st.data;
  if (prev && tick < st.membersAt) {
    // A members event arrived after this request left: keep the event's list.
    const members = prev.members ?? prev.party?.members ?? [];
    data = { ...data, members, party: { ...data.party, members, member_count: members.length } };
  }
  if (keepPreviousStack(prev?.party, data.party)) {
    data = { ...data, party: { ...data.party, stack: prev.party.stack } };
  }
  return { ...st, data, appliedFetch: tick };
}

export function applyMembersEvent(st: RoomState, evt: { members?: Member[]; member_count?: number }): RoomState {
  if (!evt || !Array.isArray(evt.members) || !st.data) return { ...st, clock: st.clock + 1 };
  const tick = st.clock + 1;
  const members = evt.members;
  const data = { ...st.data, members, party: { ...st.data.party, members, member_count: evt.member_count ?? members.length } };
  return { ...st, data, clock: tick, membersAt: tick };
}

/** The viewer's own membership flips (join/leave) only from an authoritative reply, but a members event that no
 * longer lists the viewer means they were removed: the screen should re-fetch now. */
export function viewerDropped(st: RoomState, viewerId: number | null): boolean {
  if (!st.data || viewerId == null || !st.data.party?.is_member) return false;
  const list: Member[] = st.data.members ?? [];
  return list.length > 0 && !list.some((m) => m.id === viewerId);
}

/** True when a WS stack event names a newer version than the one on screen: refresh the preview URL now. */
export function stackEventIsNewer(st: RoomState, evt: { version?: number | null; preview_version?: number | null }): boolean {
  const cur = st.data?.party?.stack ? Number(st.data.party.stack.stack_version ?? 0) : 0;
  const v = Number(evt?.version ?? evt?.preview_version ?? 0);
  return !st.data || !v || v > cur || stackVersion(st.data.party?.stack) < v;
}

/** QA B4: the host changed the target (WS `{type:"party", event:"target", target_id, stack}`). Show the new (usually
 * empty) stack at once, and drop any party GET that left before this event (it would still carry the old stack). */
export function applyTargetEvent(st: RoomState, evt: { target_id?: number | null; stack?: any; target?: any }): RoomState {
  const tick = st.clock + 1;
  if (!st.data || !evt) return { ...st, clock: tick };
  const party = { ...st.data.party, stack: evt.stack ?? null };
  if (evt.target_id !== undefined) party.target_id = evt.target_id;
  return { ...st, data: { ...st.data, party }, clock: tick, appliedFetch: tick };
}
