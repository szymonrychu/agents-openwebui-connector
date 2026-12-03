"""The shared `stack` fixture: bridge, inbound and the listeners against a fake Open WebUI that
speaks the real Socket.IO handshake, plus a fake orchestrator."""

import httpx
import pytest
from agents_common.fake_orchestrator import FakeOrchestrator
from agents_common.orchestrator import OrchestratorClient
from conftest import RELAY_TOKEN, client_for
from fake_owui import FakeOwui, Served

from agents_openwebui_connector import identity
from agents_openwebui_connector.api.app import base_app, create_service_app, create_web_app
from agents_openwebui_connector.api.artifacts import build_artifacts_router
from agents_openwebui_connector.api.service import build_service_router
from agents_openwebui_connector.api.web import build_web_router
from agents_openwebui_connector.appsocket import AppLink
from agents_openwebui_connector.artifacts import ArtifactStore
from agents_openwebui_connector.bridge import Bridge
from agents_openwebui_connector.inbound import Inbound
from agents_openwebui_connector.owui import WebuiRest
from agents_openwebui_connector.wiring import app_asgi

AUTH = {"Authorization": f"Bearer {RELAY_TOKEN}"}


class Stack:
    pass


@pytest.fixture
async def stack(settings, pool):
    s = Stack()
    manifest = identity.manifest(settings)
    s.owui = FakeOwui(manifest["public_key"], manifest["id"])
    s.link = AppLink(settings, pool)
    s.rest = WebuiRest(settings, transport=s.owui.transport())
    s.fake_orch = FakeOrchestrator()
    s.orch = OrchestratorClient(
        "http://orch", "test-token", transport=httpx.ASGITransport(app=s.fake_orch.app)
    )
    s.bridge = Bridge(settings, pool, s.link, s.rest)
    s.store = ArtifactStore(pool, settings.max_bundle_bytes)
    s.inbound = Inbound(settings, pool, s.link, s.orch)
    s.link.on_event(s.inbound.on_event)
    s.pool = pool
    s.settings = settings
    async with Served(app_asgi(s.link, None)) as server:
        client = await s.owui.connect(server.port)
        await s.owui.handshake(client)
        await s.owui.ready(client)
        preset = s.fake_orch.add_preset("p", is_default=True)
        s.session = str((await s.orch.create_session(preset.id, "chat")).id)
        s.fake_orch.sessions[s.session]["openwebui"] = "on_top"
        s.service = await client_for(
            create_service_app(
                settings,
                pool,
                build_service_router(s.bridge, s.store, settings.artifacts_base_url, s.orch),
            ),
            headers={**AUTH, "X-Orch-Session": s.session},
        )
        s.web = await client_for(create_web_app(settings, pool, build_web_router(s.bridge, s.orch)))
        artifacts_app = base_app(settings, pool, "artifacts")
        artifacts_app.include_router(build_artifacts_router(s.store))
        s.artifacts = await client_for(artifacts_app)
        yield s
        await s.artifacts.aclose()
        await s.service.aclose()
        await s.web.aclose()
    await s.rest.aclose()
    await s.orch.aclose()
