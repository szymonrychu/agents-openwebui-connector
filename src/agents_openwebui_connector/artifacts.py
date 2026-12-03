"""Versioned artifact store: bundles (nested html/js/css by relative path) and attachments."""

from __future__ import annotations

import base64
import binascii
import mimetypes
import posixpath
import secrets
from dataclasses import dataclass
from typing import Literal

from psycopg_pool import AsyncConnectionPool

from agents_openwebui_connector.api.errors import ApiError

MAX_FILES = 200
MAX_PATH = 300
ENTRY = "index.html"
TEXT_TYPES = {".js": "text/javascript", ".mjs": "text/javascript", ".css": "text/css",
              ".html": "text/html", ".htm": "text/html", ".json": "application/json",
              ".svg": "image/svg+xml", ".wasm": "application/wasm", ".map": "application/json",
              ".txt": "text/plain", ".md": "text/markdown", ".csv": "text/csv"}  # fmt: skip
Kind = Literal["bundle", "attachment"]


@dataclass(frozen=True)
class File:
    path: str
    data: bytes
    content_type: str


@dataclass(frozen=True)
class Stored:
    token: str
    version: int


def content_type_for(path: str) -> str:
    ext = posixpath.splitext(path)[1].lower()
    kind = TEXT_TYPES.get(ext) or mimetypes.guess_type(path)[0] or "application/octet-stream"
    return f"{kind}; charset=utf-8" if kind.startswith("text/") or kind.endswith("json") else kind


def clean_path(path: str) -> str:
    """A relative, normalised, forward-slash path with no dot segments; else 422."""
    parts = path.split("/")
    bad = (
        not path
        or len(path) > MAX_PATH
        or path.startswith("/")
        or "\\" in path
        or "\x00" in path
        or any(p in ("", ".", "..") for p in parts)
    )
    if bad:
        raise ApiError(422, "invalid_path", f"not a clean relative path: {path[:80]!r}")
    return path


def decode(text: str | None, data_b64: str | None) -> bytes:
    if (text is None) == (data_b64 is None):
        raise ApiError(422, "invalid_file", "give exactly one of text and base64")
    if text is not None:
        return text.encode()
    try:
        return base64.b64decode(data_b64 or "", validate=True)
    except (binascii.Error, ValueError):
        raise ApiError(422, "invalid_file", "base64 is not valid") from None


class ArtifactStore:
    def __init__(self, pool: AsyncConnectionPool, max_bytes: int):
        self._pool = pool
        self._max_bytes = max_bytes

    def check(self, files: list[File]) -> None:
        paths = [f.path for f in files]
        if not files or len(files) > MAX_FILES or len(set(paths)) != len(paths):
            raise ApiError(422, "invalid_bundle", f"1..{MAX_FILES} files with distinct paths")
        if sum(len(f.data) for f in files) > self._max_bytes:
            raise ApiError(413, "too_large", f"over {self._max_bytes} bytes")

    async def put(self, session_id: str, name: str, kind: Kind, files: list[File]) -> Stored:
        """Store `files` as the next version of the session's artifact `name`."""
        self.check(files)
        async with self._pool.connection() as conn, conn.transaction():
            await conn.execute(
                "INSERT INTO artifacts (session_id, name, kind, token) VALUES (%s, %s, %s, %s) "
                "ON CONFLICT (session_id, name) DO NOTHING",
                (session_id, name, kind, secrets.token_urlsafe(24)),
            )
            cur = await conn.execute(
                "SELECT id, token, kind FROM artifacts WHERE session_id = %s AND name = %s "
                "FOR UPDATE",
                (session_id, name),
            )
            artifact_id, token, stored_kind = await cur.fetchone()
            if stored_kind != kind:
                raise ApiError(409, "kind_conflict", f"{name!r} already exists as a {stored_kind}")
            cur = await conn.execute(
                "SELECT coalesce(max(version), 0) + 1 FROM artifact_versions "
                "WHERE artifact_id = %s",
                (artifact_id,),
            )
            version = (await cur.fetchone())[0]
            await conn.execute(
                "INSERT INTO artifact_versions (artifact_id, version) VALUES (%s, %s)",
                (artifact_id, version),
            )
            async with conn.cursor() as cursor:
                await cursor.executemany(
                    "INSERT INTO artifact_files (artifact_id, version, path, content_type, data) "
                    "VALUES (%s, %s, %s, %s, %s)",
                    [(artifact_id, version, f.path, f.content_type, f.data) for f in files],
                )
        return Stored(token, version)

    async def get(self, token: str, version: int, path: str) -> tuple[File, Kind] | None:
        async with self._pool.connection() as conn:
            cur = await conn.execute(
                "SELECT f.path, f.data, f.content_type, a.kind FROM artifacts a "
                "JOIN artifact_files f ON f.artifact_id = a.id "
                "WHERE a.token = %s AND f.version = %s AND f.path = %s",
                (token, version, path),
            )
            row = await cur.fetchone()
        return (File(row[0], bytes(row[1]), row[2]), row[3]) if row else None
