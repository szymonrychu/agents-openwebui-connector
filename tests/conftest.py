import base64
import uuid
from collections.abc import AsyncIterator, Callable, Iterator

import httpx
import psycopg
import pytest
from agents_common.db.pool import open_pool
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from psycopg import sql
from psycopg_pool import AsyncConnectionPool

from agents_openwebui_connector.settings import Settings

pytest_plugins = ["stack"]

PACKAGE = "agents_openwebui_connector"
RELAY_TOKEN = "relay-secret"
API_KEY = "app-api-key"
BASE_URL = "http://test"


def new_signing_key() -> str:
    return (
        Ed25519PrivateKey.generate()
        .private_bytes(
            serialization.Encoding.PEM,
            serialization.PrivateFormat.PKCS8,
            serialization.NoEncryption(),
        )
        .decode()
    )


@pytest.fixture
def db_url(migrated_db: Callable[[str], str]) -> str:
    """A fresh database cloned from the migrated template."""
    return migrated_db(PACKAGE)


@pytest.fixture
def conn(db_url: str) -> Iterator[psycopg.Connection]:
    with psycopg.connect(db_url, autocommit=True) as connection:
        yield connection


@pytest.fixture
def empty_db_url(pg_url: str) -> Iterator[str]:
    """A fresh database with no schema at all."""
    name = f"e_{uuid.uuid4().hex}"
    with psycopg.connect(pg_url, autocommit=True) as admin:
        admin.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(name)))
        yield f"{pg_url.rsplit('/', 1)[0]}/{name}"
        admin.execute(
            sql.SQL("DROP DATABASE IF EXISTS {} WITH (FORCE)").format(sql.Identifier(name))
        )


@pytest.fixture
def settings(db_url: str) -> Settings:
    return Settings(
        database_url=db_url,
        orchestrator_url="http://orchestrator.invalid",
        orchestrator_token="t",
        relay_token=RELAY_TOKEN,
        webui_url="http://owui.invalid",
        webui_public_url="https://chat.example.test",
        bot_token="sk-bot",
        app_url="http://connector.invalid:8004",
        app_api_key=API_KEY,
        signing_key=new_signing_key(),
        artifacts_base_url="https://artifacts.example.test",
    )


@pytest.fixture
async def pool(db_url: str) -> AsyncIterator[AsyncConnectionPool]:
    opened = await open_pool(db_url)
    yield opened
    await opened.close()


def b64(data: bytes) -> str:
    return base64.b64encode(data).decode()


def new_session() -> str:
    return str(uuid.uuid4())


async def client_for(app, **kwargs) -> httpx.AsyncClient:
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url=BASE_URL, **kwargs)
