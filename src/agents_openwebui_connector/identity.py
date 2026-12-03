"""The App identity: Ed25519 key, manifest, connection proof and the persisted installation."""

from __future__ import annotations

import hashlib
import secrets
import time
import uuid
from dataclasses import dataclass

import jwt
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from psycopg_pool import AsyncConnectionPool

from agents_openwebui_connector.settings import Settings

SCOPES = ["channels:read", "channels:messages:read", "channels:messages:write"]
PROOF_TTL_SECONDS = 30


@dataclass(frozen=True)
class Installation:
    installation_id: str
    connection_token: str


def load_private_key(pem: str) -> Ed25519PrivateKey:
    key = serialization.load_pem_private_key(pem.encode(), password=None)
    if not isinstance(key, Ed25519PrivateKey):
        raise ValueError("OWUI_SIGNING_KEY::not an Ed25519 private key")
    return key


def public_pem(key: Ed25519PrivateKey) -> str:
    return (
        key.public_key()
        .public_bytes(serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo)
        .decode()
    )


def manifest(settings: Settings) -> dict:
    key = load_private_key(settings.signing_key.get_secret_value())
    return {
        "id": f"agents-openwebui-connector-{settings.app_slug}",
        "name": settings.app_name,
        "description": "Agent sessions in Open WebUI channels",
        "public_key": public_pem(key),
        "requested_scopes": SCOPES,
    }


def proof(settings: Settings, challenge: str, app_id: str, installation: Installation) -> str:
    """The EdDSA JWT Open WebUI verifies against the manifest public key."""
    now = int(time.time())
    claims = {
        "sub": installation.installation_id,
        "app_id": app_id,
        "manifest_id": manifest(settings)["id"],
        "iat": now,
        "exp": now + PROOF_TTL_SECONDS,
        "aud": "oix:connect",
        "challenge": challenge,
        "token_hash": hashlib.sha256(installation.connection_token.encode()).hexdigest(),
    }
    key = load_private_key(settings.signing_key.get_secret_value())
    return jwt.encode(claims, key, algorithm="EdDSA", headers={"typ": "oix-connect+jwt"})


async def installation_for(
    pool: AsyncConnectionPool, presented_token: str | None
) -> Installation | None:
    """The persisted installation. No presented token means a first connect: a fresh identity is
    stored, but a stored one is never overwritten (None, so the connect is refused; clear
    app_state to re-enrol). A presented token must equal the stored one, else None."""
    async with pool.connection() as conn:
        if presented_token is None:
            fresh = Installation(str(uuid.uuid4()), secrets.token_urlsafe(48))
            cur = await conn.execute(
                "INSERT INTO app_state (id, installation_id, connection_token) VALUES (1, %s, %s) "
                "ON CONFLICT (id) DO NOTHING",
                (fresh.installation_id, fresh.connection_token),
            )
            return fresh if cur.rowcount == 1 else None
        cur = await conn.execute(
            "SELECT installation_id::text, connection_token FROM app_state WHERE id = 1"
        )
        row = await cur.fetchone()
    if row is None or not secrets.compare_digest(row[1], presented_token):
        return None
    return Installation(row[0], row[1])
