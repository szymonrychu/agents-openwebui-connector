"""Open WebUI REST: the bot service user (channels, members, app invite) and the admin
registration of the App."""

from __future__ import annotations

import httpx

from agents_openwebui_connector import identity
from agents_openwebui_connector.settings import Settings


class WebuiError(Exception):
    def __init__(self, status: int, message: str):
        self.status = status
        super().__init__(f"{status}: {message}")


class WebuiRest:
    def __init__(self, settings: Settings, transport: httpx.AsyncBaseTransport | None = None):
        self._settings = settings
        self._http = httpx.AsyncClient(base_url=settings.webui_url, timeout=15, transport=transport)

    async def aclose(self) -> None:
        await self._http.aclose()

    async def _call(self, method: str, path: str, token: str, **kwargs) -> dict | list:
        try:
            resp = await self._http.request(
                method, path, headers={"Authorization": f"Bearer {token}"}, **kwargs
            )
        except httpx.HTTPError as exc:
            raise WebuiError(503, f"{method} {path}: {exc!r}") from exc
        if resp.status_code >= 400:
            raise WebuiError(resp.status_code, f"{method} {path}")
        return resp.json()

    def _bot(self) -> str:
        return self._settings.bot_token.get_secret_value()

    async def create_channel(self, name: str) -> str:
        body = {"name": name, "type": "group", "is_private": True, "user_ids": []}
        channel = await self._call("POST", "/api/v1/channels/create", self._bot(), json=body)
        return channel["id"]

    async def invite_app(self, channel_id: str, app_id: str) -> None:
        await self._call(
            "POST", f"/api/v1/channels/{channel_id}/apps", self._bot(), json={"app_id": app_id}
        )

    async def user_id_for(self, email: str) -> str | None:
        found = await self._call(
            "GET", "/api/v1/users/search", self._bot(), params={"query": email}
        )
        for user in found.get("users", []):
            if str(user.get("email", "")).lower() == email.lower():
                return user["id"]
        return None

    async def add_member(self, channel_id: str, user_id: str) -> None:
        await self._call(
            "POST",
            f"/api/v1/channels/{channel_id}/update/members/add",
            self._bot(),
            json={"user_ids": [user_id]},
        )

    async def register_app(self) -> str:
        """Idempotent registration with the admin token: create the App when its slug is
        missing, connect it unless already connected. Returns the App id."""
        s = self._settings
        admin = s.admin_token.get_secret_value()
        apps = await self._call("GET", "/api/v1/apps", admin)
        app = next((a for a in apps if a.get("slug") == s.app_slug), None)
        if app is None:
            form = {
                "manifest": identity.manifest(s),
                "url": s.app_url,
                "api_key": s.app_api_key.get_secret_value(),
                "slug": s.app_slug,
                "granted_scopes": identity.SCOPES,
            }
            app = await self._call("POST", "/api/v1/apps", admin, json=form)
        if app.get("connection_status") != "connected":
            await self._call("POST", f"/api/v1/apps/{app['id']}/connect", admin, json={})
        return app["id"]
