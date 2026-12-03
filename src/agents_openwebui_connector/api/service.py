"""Service listener routes: what an agent does, reached through the orchestrator relay."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Query, Request
from pydantic import BaseModel, ConfigDict, Field

from agents_openwebui_connector.api.app import session_id
from agents_openwebui_connector.bridge import Bridge

PREFIX = "/openwebui/v1"


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Button(Strict):
    label: str = Field(min_length=1, max_length=200)
    action_id: str | None = Field(None, max_length=100)
    url: str | None = Field(None, max_length=2048)
    context: dict = Field(default_factory=dict)

    def dump(self) -> dict:
        return self.model_dump(exclude_none=True)


class PostBody(Strict):
    text: str = Field(max_length=32000)
    buttons: list[Button] = Field(default_factory=list, max_length=30)
    embeds: list[dict] = Field(default_factory=list, max_length=10)
    reply_to_id: str | None = None


class UpdateBody(Strict):
    message_id: str = Field(min_length=1, max_length=100)
    text: str | None = Field(None, max_length=32000)
    buttons: list[Button] | None = Field(None, max_length=30)
    embeds: list[dict] | None = Field(None, max_length=10)


class ButtonsBody(Strict):
    message_id: str = Field(min_length=1, max_length=100)
    buttons: list[Button] = Field(max_length=30)


def _dump(buttons: list[Button] | None) -> list[dict] | None:
    return None if buttons is None else [b.dump() for b in buttons]


def build_service_router(bridge: Bridge) -> APIRouter:
    router = APIRouter(prefix=PREFIX)

    def who(request: Request) -> str:
        return session_id(request)

    @router.post("/post")
    async def post(body: PostBody, session: str = Depends(who)) -> dict:
        return await bridge.post(
            session, body.text, _dump(body.buttons), body.embeds, body.reply_to_id
        )

    @router.post("/update")
    async def update(body: UpdateBody, session: str = Depends(who)) -> dict:
        return await bridge.update(
            session, body.message_id, body.text, _dump(body.buttons), body.embeds
        )

    @router.get("/read")
    async def read(
        session: str = Depends(who),
        limit: int = Query(20, ge=1, le=100),
        before: str | None = None,
    ) -> dict:
        return await bridge.read(session, limit, before)

    @router.post("/buttons")
    async def buttons(body: ButtonsBody, session: str = Depends(who)) -> dict:
        return await bridge.buttons(session, body.message_id, _dump(body.buttons) or [])

    @router.post("/channel")
    async def channel(session: str = Depends(who)) -> dict:
        channel_id = await bridge.ensure_channel(session)
        return {"channel_id": channel_id, "url": bridge.channel_url(channel_id)}

    return router
