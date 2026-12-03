"""Migrations, configuration errors and the listener gates."""

import httpx
import pytest
from agents_common.db.migrate import run_migrations
from conftest import PACKAGE, RELAY_TOKEN, client_for
from fastapi import APIRouter

from agents_openwebui_connector.api.app import create_service_app, create_web_app
from agents_openwebui_connector.cli import EXIT_CONFIG, main

pytestmark = pytest.mark.critical


def test_migrations_apply_once(empty_db_url):
    first = run_migrations(empty_db_url, PACKAGE)
    assert first and first[0].startswith("0001")
    assert run_migrations(empty_db_url, PACKAGE) == []


def test_bad_configuration_exits_78_naming_variables(monkeypatch, capsys):
    for name in ("OWUI_DATABASE_URL", "OWUI_RELAY_TOKEN", "OWUI_SIGNING_KEY"):
        monkeypatch.delenv(name, raising=False)
    assert main(["serve"]) == EXIT_CONFIG
    err = capsys.readouterr().err
    assert "OWUI_RELAY_TOKEN" in err
    assert "OWUI_SIGNING_KEY" in err


async def test_service_listener_needs_the_relay_token(settings, pool):
    async with await client_for(create_service_app(settings, pool, APIRouter())) as client:
        assert (await client.get("/healthz")).status_code == 200
        assert (await client.get("/anything")).status_code == 401
        ok = await client.get("/anything", headers={"Authorization": f"Bearer {RELAY_TOKEN}"})
        assert ok.status_code == 404


async def test_web_listener_refuses_a_foreign_peer(settings, pool):
    app = create_web_app(settings, pool, APIRouter())
    transport = httpx.ASGITransport(app=app, client=("10.1.2.3", 5000))
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        assert (await client.get("/healthz")).status_code == 200
        assert (await client.get("/openwebui/api/sessions/x/channel")).status_code == 403


def test_the_artifacts_host_must_differ_from_the_webui_and_shared_hosts(settings):
    import pytest as _pytest
    from pydantic import ValidationError

    from agents_openwebui_connector.settings import Settings

    fields = settings.model_dump()
    fields.update({k: v.get_secret_value() for k, v in settings if hasattr(v, "get_secret_value")})
    for override in (
        {"artifacts_base_url": "https://chat.example.test/x"},
        {"artifacts_base_url": "http://owui.invalid"},
        {"shared_hosts": ["artifacts.example.test"]},
    ):
        with _pytest.raises(ValidationError, match="OWUI_ARTIFACTS_BASE_URL"):
            Settings(**{**fields, **override})
