"""Users' channel messages and button presses forwarded to the orchestrator session."""

from __future__ import annotations

import asyncio
import logging
from typing import Any

from agents_common.orchestrator import (
    NotFound,
    OrchestratorClient,
    OrchestratorError,
    OrchestratorUnavailable,
)
from psycopg_pool import AsyncConnectionPool

from agents_openwebui_connector.appsocket import AppLink, OwuiError
from agents_openwebui_connector.bridge import press_text
from agents_openwebui_connector.settings import Settings

log = logging.getLogger(__name__)

POLL_PAGE = 50


class Inbound:
    def __init__(
        self,
        settings: Settings,
        pool: AsyncConnectionPool,
        link: AppLink,
        orchestrator: OrchestratorClient,
    ):
        self._settings = settings
        self._pool = pool
        self._link = link
        self._orchestrator = orchestrator

    async def _session_of(self, channel_id: str) -> str | None:
        async with self._pool.connection() as conn:
            cur = await conn.execute(
                "SELECT session_id::text FROM channels WHERE channel_id = %s", (channel_id,)
            )
            row = await cur.fetchone()
        return row[0] if row else None

    async def _claim(self, message_id: str, session_id: str) -> bool:
        """True for the first caller of a message id (events and polling both end here)."""
        async with self._pool.connection() as conn:
            cur = await conn.execute(
                "INSERT INTO inbound (message_id, session_id) VALUES (%s, %s) "
                "ON CONFLICT DO NOTHING RETURNING message_id",
                (message_id, session_id),
            )
            return await cur.fetchone() is not None

    async def _release(self, message_id: str) -> None:
        async with self._pool.connection() as conn:
            await conn.execute("DELETE FROM inbound WHERE message_id = %s", (message_id,))

    async def forward(self, message: dict[str, Any]) -> bool:
        """Forward one channel message from a user; apps and other authors are ignored."""
        if (message.get("author") or {}).get("type") != "user" or not message.get("content"):
            return False
        session_id = await self._session_of(message["channel_id"])
        if session_id is None or not await self._claim(message["id"], session_id):
            return False
        if not await self._deliver(session_id, message["content"]):
            await self._release(message["id"])  # the next poll retries
            return False
        return True

    async def _deliver(self, session_id: str, text: str) -> bool:
        try:
            await self._orchestrator.post_message(session_id, text, from_user=True)
        except NotFound:
            log.warning("session %s is gone; message dropped", session_id)
        except (OrchestratorError, OrchestratorUnavailable):
            log.warning("orchestrator refused or is down for session %s", session_id)
            return False
        return True

    async def on_event(self, payload: dict[str, Any]) -> dict[str, Any] | None:
        kind = payload.get("type")
        if kind == "channel.message.created":
            await self.forward(payload.get("message") or {})
        elif kind == "channel.action":
            await self._press(payload)
            return {"type": "ack"}
        return None

    async def _press(self, payload: dict[str, Any]) -> None:
        data = payload.get("data") or {}
        session_id = await self._session_of((payload.get("channel") or {}).get("id", ""))
        if session_id and data.get("action_id"):
            await self._deliver(session_id, press_text(data["action_id"], data.get("context")))

    async def poll_once(self) -> None:
        async with self._pool.connection() as conn:
            cur = await conn.execute("SELECT channel_id FROM channels")
            channels = [r[0] for r in await cur.fetchall()]
        for channel_id in channels:
            try:
                page = await self._link.request(
                    "list_messages", {"channel_id": channel_id, "limit": POLL_PAGE}
                )
            except OwuiError:
                return  # not connected or Open WebUI down: try again next round
            for message in reversed(page.get("messages", [])):  # oldest first
                await self.forward({**message, "channel_id": channel_id})

    async def poll_forever(self, stop: asyncio.Event) -> None:
        while not stop.is_set():
            try:
                await self.poll_once()
            except Exception:
                log.exception("poll failed")
            try:
                await asyncio.wait_for(stop.wait(), self._settings.poll_seconds)
            except TimeoutError:
                continue
