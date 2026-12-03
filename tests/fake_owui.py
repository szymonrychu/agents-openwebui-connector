"""An in-memory Open WebUI: the socket client it runs against the app listener (handshake with
proof verification, app operations over `app:request`) and the REST it serves to the bot."""

from __future__ import annotations

import socket
import uuid
from typing import Any

import httpx
import jwt
import socketio
import uvicorn
from conftest import API_KEY

APP_ID = "app-id-1"


class FakeOwui:
    def __init__(self, public_pem: str, manifest_id: str):
        self.public_pem = public_pem
        self.manifest_id = manifest_id
        self.channels: dict[str, list[dict[str, Any]]] = {}
        self.invited: list[tuple[str, str]] = []
        self.members: list[tuple[str, str]] = []
        self.users = {"alice@example.test": "u-alice"}
        self.apps: list[dict[str, Any]] = []
        self.calls: list[str] = []
        self.connection_token: str | None = None
        self.installation_id: str | None = None
        self.client: socketio.AsyncClient | None = None
        self._clock = 1000

    # REST ------------------------------------------------------------------------------------

    def transport(self) -> httpx.MockTransport:
        return httpx.MockTransport(self._rest)

    def _rest(self, request: httpx.Request) -> httpx.Response:
        method, path = request.method, request.url.path
        self.calls.append(f"{method} {path}")
        body = request.content and __import__("json").loads(request.content)
        if path == "/api/v1/channels/create":
            channel_id = f"ch-{len(self.channels) + 1}"
            self.channels[channel_id] = []
            return httpx.Response(200, json={"id": channel_id})
        if path.endswith("/apps") and path.startswith("/api/v1/channels/"):
            self.invited.append((path.split("/")[4], body["app_id"]))
            return httpx.Response(200, json={})
        if path.endswith("/members/add"):
            self.members.append((path.split("/")[4], body["user_ids"][0]))
            return httpx.Response(200, json={})
        if path == "/api/v1/users/search":
            query = request.url.params["query"]
            users = [{"id": v, "email": k} for k, v in self.users.items() if k == query]
            return httpx.Response(200, json={"users": users, "total": len(users)})
        return self._apps_rest(method, path, body)

    def _apps_rest(self, method: str, path: str, body: Any) -> httpx.Response:
        if (method, path) == ("GET", "/api/v1/apps"):
            return httpx.Response(200, json=self.apps)
        if (method, path) == ("POST", "/api/v1/apps"):
            app = {"id": APP_ID, "slug": body["slug"], "connection_status": "disconnected"}
            self.apps.append(app)
            return httpx.Response(200, json=app)
        if path.endswith("/connect"):
            self.apps[0]["connection_status"] = "connected"
            return httpx.Response(200, json=self.apps[0])
        return httpx.Response(404, json={})

    # socket ----------------------------------------------------------------------------------

    def message(self, channel_id: str, author_type: str, content: str, **extra) -> dict[str, Any]:
        self._clock += 1
        message = {
            "id": f"m-{uuid.uuid4().hex[:8]}",
            "channel_id": channel_id,
            "author": {"type": author_type, "id": "x"},
            "content": content,
            "actions": [],
            "embeds": [],
            "created_at": self._clock,
            "updated_at": self._clock,
            **extra,
        }
        self.channels[channel_id].append(message)
        return message

    async def _request(self, packet: dict[str, Any]) -> dict[str, Any]:
        op, args = packet["operation"], packet["arguments"]
        self.calls.append(f"op {op}")
        if op == "get_me":
            return {"status": 200, "data": {"id": APP_ID}}
        if op == "create_message":
            m = self.message(args["channel_id"], "app", args["content"])
            m["actions"], m["embeds"] = args.get("actions", []), args.get("embeds", [])
            return {"status": 200, "data": m}
        if op == "list_messages":
            msgs = list(reversed(self.channels[args["channel_id"]]))
            return {"status": 200, "data": {"messages": msgs[: args["limit"]], "next_cursor": None}}
        if op == "update_message":
            for msgs in self.channels.values():
                for m in msgs:
                    if m["id"] == args["message_id"]:
                        if str(m["updated_at"]) != args["etag"]:
                            return {"status": 412, "error": "stale"}
                        m["updated_at"] += 1
                        m.update(
                            content=args["content"], actions=args["actions"], embeds=args["embeds"]
                        )
                        return {"status": 200, "data": m}
        return {"status": 404, "error": "unknown"}

    async def connect(self, port: int, api_key: str = API_KEY) -> socketio.AsyncClient:
        client = socketio.AsyncClient()
        client.on("app:request", self._request, namespace="/apps")
        await client.connect(
            f"http://127.0.0.1:{port}",
            socketio_path="socket.io",
            headers={"Authorization": f"Bearer {api_key}"},
            namespaces=["/apps"],
            transports=["websocket"],
        )
        self.client = client
        return client

    async def handshake(self, client: socketio.AsyncClient, token: str | None = None) -> dict:
        challenge = str(uuid.uuid4())
        reply = await client.call(
            "app:connect",
            {"app_id": APP_ID, "challenge": challenge, "connection_token": token},
            namespace="/apps",
            timeout=10,
        )
        if reply["status"] == 200:
            data = reply["data"]
            claims = jwt.decode(
                data["proof"], self.public_pem, algorithms=["EdDSA"], audience="oix:connect"
            )
            assert claims["challenge"] == challenge
            assert claims["sub"] == data["installation_id"]
            assert claims["manifest_id"] == self.manifest_id
            self.connection_token, self.installation_id = (
                data["connection_token"],
                data["installation_id"],
            )
        return reply

    async def ready(self, client: socketio.AsyncClient) -> Any:
        return await client.call("app:ready", {}, namespace="/apps", timeout=10)

    async def event(self, payload: dict[str, Any]) -> Any:
        assert self.client is not None
        return await self.client.call("app:event", payload, namespace="/apps", timeout=10)


class Served:
    """An ASGI app served by uvicorn on a free local port."""

    def __init__(self, app):
        self._sock = socket.socket()
        self._sock.bind(("127.0.0.1", 0))
        self.port = self._sock.getsockname()[1]
        self._server = uvicorn.Server(uvicorn.Config(app, log_level="warning"))

    async def __aenter__(self):
        import asyncio

        self._task = asyncio.create_task(self._server.serve(sockets=[self._sock]))
        while not self._server.started:
            await asyncio.sleep(0.01)
        return self

    async def __aexit__(self, *exc):
        self._server.should_exit = True
        await self._task
