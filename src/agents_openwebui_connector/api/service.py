"""Service listener routes: what an agent does, reached through the orchestrator relay."""

from __future__ import annotations

from typing import Annotated

from agents_common.orchestrator import OrchestratorClient
from fastapi import APIRouter, Depends, Query, Request
from pydantic import BaseModel, ConfigDict, Field

from agents_openwebui_connector.api.app import session_id
from agents_openwebui_connector.api.errors import ApiError
from agents_openwebui_connector.artifacts import (
    ENTRY,
    ArtifactStore,
    File,
    clean_path,
    content_type_for,
    decode,
)
from agents_openwebui_connector.bridge import Bridge
from agents_openwebui_connector.enabled import require_enabled

PREFIX = "/openwebui/v1"


_TOKEN = r"[A-Za-z0-9][A-Za-z0-9!#$&^_.+-]{0,126}"
ContentType = Annotated[
    str,
    Field(max_length=200, pattern=rf"^{_TOKEN}/{_TOKEN}(; ?[A-Za-z0-9_-]+=[A-Za-z0-9._+-]+)*$"),
]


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


class FileBody(Strict):
    path: str = Field(max_length=300)
    text: str | None = None
    base64: str | None = None
    content_type: ContentType | None = None

    def to_file(self) -> File:
        path = clean_path(self.path)
        return File(
            path, decode(self.text, self.base64), self.content_type or content_type_for(path)
        )


class ArtifactBody(Strict):
    name: Annotated[str, Field(pattern=r"^[A-Za-z0-9][A-Za-z0-9._-]{0,99}$")]
    files: list[FileBody] = Field(min_length=1)
    entry: str = ENTRY
    title: str | None = Field(None, max_length=200)
    announce: bool = True


class AttachBody(Strict):
    name: Annotated[str, Field(pattern=r"^[A-Za-z0-9][A-Za-z0-9._ -]{0,99}$")]
    text: str | None = None
    base64: str | None = None
    content_type: ContentType | None = None
    message: str | None = Field(None, max_length=2000)


def _dump(buttons: list[Button] | None) -> list[dict] | None:
    return None if buttons is None else [b.dump() for b in buttons]


def add_artifact_routes(
    router: APIRouter, bridge: Bridge, store: ArtifactStore, artifacts_base_url: str
) -> None:
    def who(request: Request) -> str:
        return session_id(request)

    def link(token: str, version: int, path: str) -> str:
        return f"{artifacts_base_url}/a/{token}/{version}/{path}"

    @router.post("/artifact")
    async def artifact(body: ArtifactBody, session: str = Depends(who)) -> dict:
        files = [f.to_file() for f in body.files]
        entry = clean_path(body.entry)
        if entry not in {f.path for f in files}:
            raise ApiError(422, "invalid_bundle", f"entry {entry!r} is not among the files")
        stored = await store.put(session, body.name, "bundle", files)
        url = link(stored.token, stored.version, entry)
        result: dict = {"version": stored.version, "url": url}
        if body.announce:
            title = body.title or body.name
            text = f"**{title}** (version {stored.version})\n\n[Open in a new tab]({url})"
            result["message_id"] = (await bridge.post(session, text))["message_id"]
        return result

    @router.post("/attach")
    async def attach(body: AttachBody, session: str = Depends(who)) -> dict:
        path = clean_path(body.name.replace(" ", "_"))
        data = decode(body.text, body.base64)
        file = File(path, data, body.content_type or content_type_for(path))
        stored = await store.put(session, f"attach-{path}", "attachment", [file])
        url = link(stored.token, stored.version, path)
        text = f"{body.message}\n\n" if body.message else ""
        posted = await bridge.post(session, f"{text}Attachment: [{path}]({url})")
        return {"version": stored.version, "url": url, "message_id": posted["message_id"]}


def build_service_router(
    bridge: Bridge, store: ArtifactStore, artifacts_base_url: str, orchestrator: OrchestratorClient
) -> APIRouter:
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
        await require_enabled(orchestrator, session)
        channel_id = await bridge.ensure_channel(session)
        return {"channel_id": channel_id, "url": bridge.channel_url(channel_id)}

    add_artifact_routes(router, bridge, store, artifacts_base_url)
    return router
