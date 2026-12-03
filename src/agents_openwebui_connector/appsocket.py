"""The Socket.IO server Open WebUI dials (namespace /apps): handshake, events in, operations out."""

from __future__ import annotations

import hmac
import logging
from collections.abc import Awaitable, Callable
from typing import Any

import socketio
from psycopg_pool import AsyncConnectionPool

from agents_openwebui_connector import identity
from agents_openwebui_connector.settings import Settings

log = logging.getLogger(__name__)

NAMESPACE = "/apps"
MAX_PACKET = 16 * 1024 * 1024
OPERATION_TIMEOUT = 10

EventHandler = Callable[[dict[str, Any]], Awaitable[dict[str, Any] | None]]


class OwuiError(Exception):
    """An operation refused by Open WebUI (status as in its ack) or no live connection (503)."""

    def __init__(self, status: int, message: str):
        self.status = status
        super().__init__(f"{status}: {message}")


class _Json:
    @staticmethod
    def dumps(value: Any, **kwargs: Any) -> str:
        import json

        return json.dumps(value, **{**kwargs, "ensure_ascii": False, "separators": (",", ":")})

    @staticmethod
    def loads(value: str, **kwargs: Any) -> Any:
        import json

        return json.loads(value, **kwargs)


class AppLink:
    """One live connection from Open WebUI. `request` runs an app operation on it."""

    def __init__(self, settings: Settings, pool: AsyncConnectionPool):
        self._settings = settings
        self._pool = pool
        self._app_id: str | None = None
        self._sid: str | None = None
        self._ready = False
        self._on_event: EventHandler | None = None
        self.sio = socketio.AsyncServer(
            async_mode="asgi",
            namespaces=[NAMESPACE],
            max_http_buffer_size=MAX_PACKET,
            json=_Json,
            cors_allowed_origins=[],
        )
        self.sio.on("connect", self._connect, namespace=NAMESPACE)
        self.sio.on("disconnect", self._disconnect, namespace=NAMESPACE)
        self.sio.on("app:connect", self._handshake, namespace=NAMESPACE)
        self.sio.on("app:ready", self._ready_check, namespace=NAMESPACE)
        self.sio.on("app:event", self._event, namespace=NAMESPACE)

    def asgi(self) -> socketio.ASGIApp:
        return socketio.ASGIApp(self.sio, socketio_path="socket.io")

    def on_event(self, handler: EventHandler) -> None:
        self._on_event = handler

    @property
    def connected(self) -> bool:
        return self._sid is not None and self._ready

    async def _connect(self, sid: str, environ: dict[str, Any], auth: Any = None) -> None:
        presented = environ.get("HTTP_AUTHORIZATION", "")
        expected = f"Bearer {self._settings.app_api_key.get_secret_value()}"
        if not hmac.compare_digest(presented.encode(), expected.encode()):
            raise socketio.exceptions.ConnectionRefusedError("unauthorized")
        self._sid = sid
        self._ready = False

    async def _disconnect(self, sid: str, *_: Any) -> None:
        if sid == self._sid:
            self._sid, self._ready = None, False

    async def _handshake(self, sid: str, data: dict[str, Any]) -> dict[str, Any]:
        app_id, challenge = data.get("app_id"), data.get("challenge")
        if not isinstance(app_id, str) or not isinstance(challenge, str):
            return {"status": 400, "error": "invalid handshake"}
        installation = await identity.installation_for(self._pool, data.get("connection_token"))
        if installation is None:
            return {"status": 403, "error": "unknown connection token"}
        self._app_id = app_id
        return {
            "status": 200,
            "data": {
                "connection_token": installation.connection_token,
                "installation_id": installation.installation_id,
                "proof": identity.proof(self._settings, challenge, app_id, installation),
            },
        }

    async def _ready_check(self, sid: str, data: Any = None) -> dict[str, Any]:
        if sid == self._sid:
            self._ready = True
        return {"status": 200, "data": {"received": True}}

    async def _event(self, sid: str, payload: dict[str, Any]) -> dict[str, Any]:
        if sid != self._sid or self._on_event is None or not isinstance(payload, dict):
            return {"status": 403, "error": "not ready"}
        try:
            data = await self._on_event(payload)
        except Exception:
            log.exception("event %s failed", payload.get("type"))
            data = None
        return {"status": 200, "data": data if data is not None else {"received": True}}

    async def request(self, operation: str, arguments: dict[str, Any] | None = None) -> Any:
        if not self.connected:
            raise OwuiError(503, "Open WebUI is not connected")
        try:
            result = await self.sio.call(
                "app:request",
                {"operation": operation, "arguments": arguments or {}},
                to=self._sid,
                namespace=NAMESPACE,
                timeout=OPERATION_TIMEOUT,
            )
        except (TimeoutError, socketio.exceptions.TimeoutError):
            raise OwuiError(504, f"{operation} timed out") from None
        if not isinstance(result, dict) or result.get("status") != 200:
            error = result.get("error") if isinstance(result, dict) else "bad reply"
            status = result.get("status", 502) if isinstance(result, dict) else 502
            raise OwuiError(int(status), str(error))
        return result.get("data")

    async def app_id(self) -> str:
        """Our App id in Open WebUI (learned from the handshake or get_me)."""
        if self._app_id is None:
            self._app_id = (await self.request("get_me"))["id"]
        return self._app_id
