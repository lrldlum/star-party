"""Websocket fan-out for Star Party chat. The worker writes rows; this loop delivers them.

Zero-desync hardening (Nov 23 2026):
- every socket is registered with the user it authenticated as, so leaving a party closes that user's sockets with
  4403 at once (a left member never keeps receiving the room);
- the pump walks a max-id cursor (with a small look-back for ids committed out of order) instead of only the newest
  40 rows, so a burst of system messages across parties can never be skipped;
- `_seen` / `_deleted` keep every event delivered once per process; clients dedupe by message id anyway and
  re-read the authoritative tail on every (re)connect.
"""

from __future__ import annotations

import asyncio
from typing import Any

from sqlalchemy import select

from .db import session
from .models import PartyMessage
from .party_logic import message_payload

LOOKBACK = 50
BATCH = 500


class Hub:
    def __init__(self) -> None:
        self.rooms: dict[int, set] = {}
        self.users: dict[Any, int | None] = {}
        self.loop: asyncio.AbstractEventLoop | None = None
        self._seen: set[int] = set()
        self._deleted: set[int] = set()
        self._cursor = 0

    def add(self, party_id: int, socket, user_id: int | None = None) -> None:
        self.rooms.setdefault(party_id, set()).add(socket)
        self.users[socket] = user_id

    def drop(self, party_id: int, socket) -> None:
        self.rooms.get(party_id, set()).discard(socket)
        self.users.pop(socket, None)

    def sockets_for(self, party_id: int, user_id: int) -> list:
        return [s for s in self.rooms.get(party_id, set()) if self.users.get(s) == user_id]

    async def broadcast(self, party_id: int, payload: dict) -> None:
        dead = []
        for socket in list(self.rooms.get(party_id, set())):
            try:
                await socket.send_json(payload)
            except Exception:
                dead.append(socket)
        for socket in dead:
            self.drop(party_id, socket)

    async def kick(self, party_id: int, user_id: int, code: int = 4403) -> None:
        for socket in self.sockets_for(party_id, user_id):
            self.drop(party_id, socket)
            try:
                await socket.close(code=code)
            except Exception:
                pass

    def _submit(self, coro) -> None:
        if self.loop is None:
            coro.close()
            return
        try:
            running = asyncio.get_running_loop()
        except RuntimeError:
            running = None
        if running is self.loop:
            self.loop.create_task(coro)
        else:
            asyncio.run_coroutine_threadsafe(coro, self.loop)

    def publish(self, party_id: int, payload: dict) -> None:
        self._submit(self.broadcast(party_id, payload))

    def publish_kick(self, party_id: int, user_id: int) -> None:
        self._submit(self.kick(party_id, user_id))

    def _new_rows(self) -> list[tuple[str, dict]]:
        db = session()
        try:
            start = max(0, self._cursor - LOOKBACK)
            rows = db.scalars(
                select(PartyMessage).where(PartyMessage.id > start).order_by(PartyMessage.id).limit(BATCH)
            ).all()
            events = []
            for message in rows:
                self._cursor = max(self._cursor, int(message.id))
                if message.deleted_at is None and message.id not in self._seen:
                    self._seen.add(message.id)
                    events.append(("chat", {"type": "chat", "message": message_payload(db, message)}))
            # Deletes can land on any older row (moderation): check recent deletions too.
            deleted = db.scalars(
                select(PartyMessage).where(PartyMessage.deleted_at.is_not(None)).order_by(PartyMessage.id.desc()).limit(200)
            ).all()
            for message in reversed(deleted):
                if message.id not in self._deleted:
                    self._deleted.add(message.id)
                    self._seen.add(message.id)
                    events.append(("delete", {"type": "delete", "party_id": message.party_id, "id": message.id}))
            return events
        finally:
            db.close()

    async def pump(self) -> None:
        # Skip history that already existed when the process started.
        await asyncio.to_thread(self._prime)
        while True:
            try:
                events = await asyncio.to_thread(self._new_rows)
                for _kind, payload in events:
                    party_id = payload.get("party_id") or payload.get("message", {}).get("party_id")
                    if party_id:
                        await self.broadcast(int(party_id), payload)
            except Exception:
                pass
            await asyncio.sleep(0.8)

    def _prime(self) -> None:
        db = session()
        try:
            ids = db.scalars(select(PartyMessage.id)).all()
            self._seen.update(int(item) for item in ids)
            self._cursor = max([int(i) for i in ids] or [0])
            deleted = db.scalars(select(PartyMessage.id).where(PartyMessage.deleted_at.is_not(None))).all()
            self._deleted.update(int(item) for item in deleted)
        finally:
            db.close()


hub = Hub()
