"""One channel per agent session: ensure, post, update, read, buttons."""

from __future__ import annotations

import asyncio
import json
from typing import Any

from psycopg_pool import AsyncConnectionPool

from agents_openwebui_connector.api.errors import ApiError
from agents_openwebui_connector.appsocket import AppLink, OwuiError
from agents_openwebui_connector.owui import WebuiError, WebuiRest
from agents_openwebui_connector.settings import Settings

PAGE = 100
MAX_PAGES = 5


def _upstream(exc: OwuiError | WebuiError) -> ApiError:
    status = 404 if exc.status == 404 else 502 if exc.status < 500 else 503
    return ApiError(status, "upstream_error", str(exc))


def _simple(message: dict[str, Any]) -> dict[str, Any]:
    author = message.get("author") or {}
    return {
        "message_id": message["id"],
        "author_type": author.get("type"),
        "content": message.get("content", ""),
        "created_at": message.get("created_at"),
        "etag": str(message.get("updated_at", "")),
        "actions": _actions_of(message),
    }


def _actions_of(message: dict[str, Any]) -> list[dict[str, Any]]:
    return message.get("actions") or ((message.get("data") or {}).get("app") or {}).get(
        "actions", []
    )


def _embeds_of(message: dict[str, Any]) -> list[dict[str, Any]]:
    return message.get("embeds") or ((message.get("data") or {}).get("app") or {}).get("embeds", [])


class Bridge:
    def __init__(
        self, settings: Settings, pool: AsyncConnectionPool, link: AppLink, rest: WebuiRest
    ):
        self._settings = settings
        self._pool = pool
        self._link = link
        self._rest = rest
        self._locks: dict[str, asyncio.Lock] = {}

    def channel_url(self, channel_id: str) -> str:
        return f"{self._settings.webui_public_url}/channels/{channel_id}"

    async def _stored(self, session_id: str) -> str | None:
        async with self._pool.connection() as conn:
            cur = await conn.execute(
                "SELECT channel_id FROM channels WHERE session_id = %s", (session_id,)
            )
            row = await cur.fetchone()
        return row[0] if row else None

    async def ensure_channel(self, session_id: str, email: str | None = None) -> str:
        """The session's channel id, created on first use; `email` is added as a member."""
        async with self._locks.setdefault(session_id, asyncio.Lock()):
            try:
                channel_id = await self._stored(session_id) or await self._create(session_id)
                if email:
                    await self._add_member(session_id, channel_id, email)
            except (OwuiError, WebuiError) as exc:
                raise _upstream(exc) from exc
            return channel_id

    async def _create(self, session_id: str) -> str:
        app_id = await self._link.app_id()  # fails before a channel exists when not connected
        channel_id = await self._rest.create_channel(f"session-{session_id[:8]}")
        await self._rest.invite_app(channel_id, app_id)
        async with self._pool.connection() as conn:
            await conn.execute(
                "INSERT INTO channels (session_id, channel_id) VALUES (%s, %s)",
                (session_id, channel_id),
            )
        return channel_id

    async def _add_member(self, session_id: str, channel_id: str, email: str) -> None:
        email = email.strip().lower()
        async with self._pool.connection() as conn:
            cur = await conn.execute(
                "SELECT 1 FROM channel_members WHERE session_id = %s AND email = %s",
                (session_id, email),
            )
            if await cur.fetchone():
                return
        user_id = await self._rest.user_id_for(email)
        if user_id is None:
            raise ApiError(
                409, "user_unknown", "the user has not signed in to Open WebUI yet; open it once"
            )
        await self._rest.add_member(channel_id, user_id)
        async with self._pool.connection() as conn:
            await conn.execute(
                "INSERT INTO channel_members (session_id, email) VALUES (%s, %s) "
                "ON CONFLICT DO NOTHING",
                (session_id, email),
            )

    async def post(
        self,
        session_id: str,
        text: str,
        actions: list[dict] | None = None,
        embeds: list[dict] | None = None,
        reply_to_id: str | None = None,
    ) -> dict[str, Any]:
        channel_id = await self.ensure_channel(session_id)
        args: dict[str, Any] = {"channel_id": channel_id, "content": text}
        if actions:
            args["actions"] = actions
        if embeds:
            args["embeds"] = embeds
        if reply_to_id:
            args["reply_to_id"] = reply_to_id
        try:
            created = await self._link.request("create_message", args)
        except OwuiError as exc:
            raise _upstream(exc) from exc
        return {"message_id": created["id"], "etag": str(created.get("updated_at", ""))}

    async def _list(self, channel_id: str, limit: int, before: str | None) -> dict[str, Any]:
        args: dict[str, Any] = {"channel_id": channel_id, "limit": limit}
        if before:
            args["before"] = before
        try:
            return await self._link.request("list_messages", args)
        except OwuiError as exc:
            raise _upstream(exc) from exc

    async def read(self, session_id: str, limit: int = 20, before: str | None = None) -> dict:
        channel_id = await self.ensure_channel(session_id)
        page = await self._list(channel_id, limit, before)
        return {
            "messages": [_simple(m) for m in page.get("messages", [])],
            "next_cursor": page.get("next_cursor"),
        }

    async def _find(self, channel_id: str, message_id: str) -> dict[str, Any]:
        """The message in this session's own channel; an id of any other channel is a 404."""
        before: str | None = None
        for _ in range(MAX_PAGES):
            page = await self._list(channel_id, PAGE, before)
            for message in page.get("messages", []):
                if message["id"] == message_id:
                    return message
            before = page.get("next_cursor")
            if not before:
                break
        raise ApiError(404, "not_found", "message not found in the session channel")

    async def update(
        self,
        session_id: str,
        message_id: str,
        text: str | None = None,
        actions: list[dict] | None = None,
        embeds: list[dict] | None = None,
    ) -> dict[str, Any]:
        """Patch one of our messages: omitted fields keep their current value."""
        channel_id = await self.ensure_channel(session_id)
        current = await self._find(channel_id, message_id)
        if (current.get("author") or {}).get("type") != "app":
            raise ApiError(403, "not_ours", "only messages posted by the app can be updated")
        args = {
            "message_id": message_id,
            "etag": str(current.get("updated_at", "")),
            "content": current.get("content", "") if text is None else text,
            "actions": _actions_of(current) if actions is None else actions,
            "embeds": _embeds_of(current) if embeds is None else embeds,
        }
        try:
            updated = await self._link.request("update_message", args)
        except OwuiError as exc:
            raise _upstream(exc) from exc
        return {"message_id": message_id, "etag": str(updated.get("updated_at", ""))}

    async def buttons(self, session_id: str, message_id: str, buttons: list[dict]) -> dict:
        """Replace the buttons of one of our messages (an empty list removes them)."""
        return await self.update(session_id, message_id, actions=buttons)


def press_text(action_id: str, context: Any) -> str:
    """The text an agent receives for a button press."""
    ctx = json.dumps(context, ensure_ascii=True, sort_keys=True) if context else "{}"
    return f"[open webui button pressed] action_id={action_id} context={ctx}"
