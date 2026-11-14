"""Websocket fan-out for Star Party chat. The worker writes rows; this loop delivers them."""

from __future__ import annotations

import asyncio
from typing import Any

from sqlalchemy import select

from .db import session
from .models import PartyMessage
from .party_logic import message_payload


class Hub:
    def __init__(self) -> None:
        self.rooms: dict[int, set] = {}
        self.loop: asyncio.AbstractEventLoop | None = None
        self._seen: set[int] = set()
        self._deleted: set[int] = set()

    def add(self, party_id: int, socket) -> None:
        self.rooms.setdefault(party_id, set()).add(socket)

    def drop(self, party_id: int, socket) -> None:
        self.rooms.get(party_id, set()).discard(socket)

    async def broadcast(self, party_id: int, payload: dict) -> None:
        dead = []
        for socket in list(self.rooms.get(party_id, set())):
            try:
                await socket.send_json(payload)
            except Exception:
                dead.append(socket)
        for socket in dead:
            self.drop(party_id, socket)

    def publish(self, party_id: int, payload: dict) -> None:
        if self.loop is None:
            return
        asyncio.run_coroutine_threadsafe(self.broadcast(party_id, payload), self.loop)

    def _new_rows(self) -> list[tuple[str, dict]]:
        db = session()
        try:
            rows = db.scalars(select(PartyMessage).order_by(PartyMessage.id.desc()).limit(40)).all()
            events = []
            for message in reversed(rows):
                if message.deleted_at and message.id not in self._deleted:
                    self._deleted.add(message.id)
                    events.append(("delete", {"type": "delete", "party_id": message.party_id, "id": message.id}))
                elif message.id not in self._seen and message.deleted_at is None:
                    self._seen.add(message.id)
                    events.append(("chat", {"type": "chat", "message": message_payload(db, message)}))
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
            deleted = db.scalars(select(PartyMessage.id).where(PartyMessage.deleted_at.is_not(None))).all()
            self._deleted.update(int(item) for item in deleted)
        finally:
            db.close()


hub = Hub()
