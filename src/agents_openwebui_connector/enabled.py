"""The per-session switch: a session may use the Open WebUI chat only when its orchestrator
SessionView has `openwebui` set ("on_top" or "instead")."""

from __future__ import annotations

from agents_common.orchestrator import NotFound, OrchestratorClient, OrchestratorUnavailable

from agents_openwebui_connector.api.errors import ApiError


async def require_enabled(orchestrator: OrchestratorClient, session_id: str) -> None:
    """Return when the session exists and has openwebui set; else raise the matching ApiError.

    agents-common's Session model drops the field, so the raw view is read through the
    client's request method (the same GET that checks the session exists).
    """
    try:
        view = await orchestrator._request("GET", f"/api/v1/sessions/{session_id}")  # noqa: SLF001
    except NotFound:
        raise ApiError(404, "not_found", "unknown session") from None
    except OrchestratorUnavailable:
        raise ApiError(503, "upstream_unavailable", "the orchestrator is unreachable") from None
    if not (isinstance(view, dict) and view.get("openwebui") in ("on_top", "instead")):
        raise ApiError(403, "openwebui_not_enabled", "this session does not use Open WebUI")
