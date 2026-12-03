"""The artifacts listener: bundles served read-only under capability URLs on their own origin,
never next to Open WebUI or agents-web (scripts of a bundle must not reach their cookies)."""

from __future__ import annotations

import posixpath
from typing import Annotated
from urllib.parse import quote

from fastapi import APIRouter, Path
from fastapi.responses import RedirectResponse, Response

from agents_openwebui_connector.api.errors import ApiError
from agents_openwebui_connector.artifacts import ENTRY, ArtifactStore

MAX_VERSION = 2**31 - 1
HEADERS = {
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "no-referrer",
    "Cache-Control": "private, max-age=300",
    # Inline scripts plus https CDN scripts, styles, images, fonts and media work; frames are
    # same-origin or https; fetches, XHR and sockets are limited to this origin; any page may
    # frame a bundle (the channel link opens a tab).
    "Content-Security-Policy": (
        "default-src 'self' 'unsafe-inline' 'unsafe-eval' data: blob:; "
        "script-src 'self' 'unsafe-inline' 'unsafe-eval' data: blob: https:; "
        "style-src 'self' 'unsafe-inline' data: blob: https:; "
        "img-src 'self' data: blob: https:; font-src 'self' data: blob: https:; "
        "media-src 'self' data: blob: https:; frame-src 'self' data: blob: https:; "
        "connect-src 'self'; base-uri 'self'; form-action 'self'; frame-ancestors *"
    ),
}


def build_artifacts_router(store: ArtifactStore) -> APIRouter:
    router = APIRouter()

    @router.get("/a/{token}/{version}")
    async def no_slash(token: str, version: str) -> RedirectResponse:
        return RedirectResponse(f"/a/{quote(token)}/{quote(version)}/", status_code=307)

    @router.get("/a/{token}/{version}/{path:path}")
    async def serve(
        token: str, version: Annotated[int, Path(ge=1, le=MAX_VERSION)], path: str
    ) -> Response:
        path = path or ENTRY
        if path.endswith("/"):
            path += ENTRY
        found = None if ".." in path.split("/") else await store.get(token, version, path)
        if found is None:
            raise ApiError(404, "not_found", "no such file")
        file, kind = found
        headers = dict(HEADERS)
        if kind == "attachment":
            name = quote(posixpath.basename(file.path))
            headers["Content-Disposition"] = f"attachment; filename*=UTF-8''{name}"
        return Response(file.data, media_type=file.content_type, headers=headers)

    return router
