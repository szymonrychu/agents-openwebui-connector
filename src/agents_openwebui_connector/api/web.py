"""Web listener route for agents-web: the channel URL of a session (ensured on first call)."""

from __future__ import annotations

import uuid

from agents_common.orchestrator import NotFound, OrchestratorClient, OrchestratorUnavailable
from fastapi import APIRouter, Request

from agents_openwebui_connector.api.errors import ApiError
from agents_openwebui_connector.bridge import Bridge

EMAIL_HEADER = "X-Forwarded-Email"


def build_web_router(bridge: Bridge, orchestrator: OrchestratorClient) -> APIRouter:
    router = APIRouter(prefix="/openwebui/api")

    @router.get("/sessions/{session}/channel")
    async def channel(session: str, request: Request) -> dict:
        email = request.headers.get(EMAIL_HEADER, "").strip()
        if not email:
            raise ApiError(401, "unauthorized", f"{EMAIL_HEADER} is required")
        try:
            session = str(uuid.UUID(session))
        except ValueError:
            raise ApiError(404, "not_found", "unknown session") from None
        try:
            await orchestrator.get_session(session)
        except NotFound:
            raise ApiError(404, "not_found", "unknown session") from None
        except OrchestratorUnavailable:
            raise ApiError(503, "upstream_unavailable", "the orchestrator is unreachable") from None
        channel_id = await bridge.ensure_channel(session, email)
        return {"url": bridge.channel_url(channel_id)}

    return router
