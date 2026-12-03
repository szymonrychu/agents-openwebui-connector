"""The Socket.IO handshake as Open WebUI performs it."""

import pytest
import socketio
from conftest import API_KEY
from fake_owui import FakeOwui, Served

from agents_openwebui_connector import identity
from agents_openwebui_connector.appsocket import AppLink
from agents_openwebui_connector.wiring import app_asgi

pytestmark = pytest.mark.critical


@pytest.fixture
async def served(settings, pool):
    link = AppLink(settings, pool)
    owui = FakeOwui(identity.manifest(settings)["public_key"], identity.manifest(settings)["id"])
    async with Served(app_asgi(link, None)) as server:
        yield link, owui, server


async def test_handshake_proof_verifies_and_the_token_is_stable_across_reconnects(served):
    link, owui, server = served
    client = await owui.connect(server.port)
    first = await owui.handshake(client)
    assert first["status"] == 200
    assert (await owui.ready(client)) == {"status": 200, "data": {"received": True}}
    assert link.connected
    token, installation = owui.connection_token, owui.installation_id
    await client.disconnect()

    again = await owui.connect(server.port)
    reply = await owui.handshake(again, token)
    assert reply["status"] == 200
    assert (owui.connection_token, owui.installation_id) == (token, installation)


async def test_a_wrong_connection_token_is_refused(served):
    _, owui, server = served
    client = await owui.connect(server.port)
    await owui.handshake(client)
    reply = await owui.handshake(client, "not-the-token")
    assert reply["status"] == 403


async def test_a_wrong_api_key_cannot_connect(served):
    _, owui, server = served
    with pytest.raises(socketio.exceptions.ConnectionError):
        await owui.connect(server.port, api_key=API_KEY + "x")


async def test_operations_need_a_ready_connection(served):
    from agents_openwebui_connector.appsocket import OwuiError

    link, owui, server = served
    with pytest.raises(OwuiError) as exc:
        await link.request("get_me")
    assert exc.value.status == 503
    client = await owui.connect(server.port)
    await owui.handshake(client)
    await owui.ready(client)
    assert (await link.request("get_me"))["id"]


async def test_a_connect_without_a_token_never_overwrites_a_stored_identity(served):
    _, owui, server = served
    first = await owui.connect(server.port)
    assert (await owui.handshake(first))["status"] == 200
    token, installation = owui.connection_token, owui.installation_id
    await first.disconnect()

    intruder = await owui.connect(server.port)
    assert (await owui.handshake(intruder))["status"] != 200
    await intruder.disconnect()

    again = await owui.connect(server.port)
    reply = await owui.handshake(again, token)
    assert reply["status"] == 200 and owui.installation_id == installation
