"""Channel per session, agent operations, inbound forwarding and registration, against a fake
Open WebUI that speaks the real Socket.IO handshake."""

import pytest
from conftest import client_for, new_session
from stack import AUTH, Stack

from agents_openwebui_connector.api.app import create_service_app
from agents_openwebui_connector.api.service import PREFIX, build_service_router


def user_says(s: Stack, text: str, channel: str = "ch-1", **kw) -> dict:
    return s.owui.message(channel, "user", text, **kw)


def event(message: dict) -> dict:
    return {"type": "channel.message.created", "message": message}


def forwarded(s: Stack) -> list[str]:
    return [m["text"] for m in s.fake_orch.messages.values()]


@pytest.mark.critical
async def test_web_channel_is_created_once_and_the_user_added_once(stack):
    s = stack
    first = await s.web.get(
        f"/openwebui/api/sessions/{s.session}/channel",
        headers={"X-Forwarded-Email": "alice@example.test"},
    )
    second = await s.web.get(
        f"/openwebui/api/sessions/{s.session}/channel",
        headers={"X-Forwarded-Email": "alice@example.test"},
    )
    assert first.status_code == 200
    assert first.json() == second.json() == {"url": "https://chat.example.test/channels/ch-1"}
    assert len(s.owui.channels) == 1
    assert s.owui.invited == [("ch-1", "app-id-1")]
    assert s.owui.members == [("ch-1", "u-alice")]


async def test_web_channel_refuses_unknown_user_session_and_missing_identity(stack):
    s = stack
    path = f"/openwebui/api/sessions/{s.session}/channel"
    assert (await s.web.get(path)).status_code == 401
    unknown = await s.web.get(path, headers={"X-Forwarded-Email": "bob@example.test"})
    assert unknown.status_code == 409
    assert unknown.json()["error"]["code"] == "user_unknown"
    gone = await s.web.get(
        f"/openwebui/api/sessions/{new_session()}/channel",
        headers={"X-Forwarded-Email": "alice@example.test"},
    )
    assert gone.status_code == 404


async def test_agent_posts_updates_reads_and_sets_buttons(stack):
    s = stack
    posted = (await s.service.post(f"{PREFIX}/post", json={"text": "hello"})).json()
    assert s.owui.channels["ch-1"][0]["content"] == "hello"

    edited = await s.service.post(
        f"{PREFIX}/update", json={"message_id": posted["message_id"], "text": "hello again"}
    )
    assert edited.status_code == 200
    assert s.owui.channels["ch-1"][0]["content"] == "hello again"

    pressed = await s.service.post(
        f"{PREFIX}/buttons",
        json={
            "message_id": posted["message_id"],
            "buttons": [{"label": "Go", "action_id": "go", "context": {"n": 1}}],
        },
    )
    assert pressed.status_code == 200
    stored = s.owui.channels["ch-1"][0]
    assert stored["content"] == "hello again"
    assert stored["actions"] == [{"label": "Go", "action_id": "go", "context": {"n": 1}}]

    user_says(s, "hi agent")
    read = (await s.service.get(f"{PREFIX}/read")).json()
    assert [m["content"] for m in read["messages"]] == ["hi agent", "hello again"]
    assert read["messages"][0]["author_type"] == "user"


async def test_an_agent_cannot_update_a_message_of_another_channel_or_a_user_message(stack):
    s = stack
    await s.service.post(f"{PREFIX}/post", json={"text": "mine"})
    s.owui.channels["other"] = []
    foreign = s.owui.message("other", "app", "not yours")
    refused = await s.service.post(
        f"{PREFIX}/update", json={"message_id": foreign["id"], "text": "x"}
    )
    assert refused.status_code == 404
    human = user_says(s, "user words")
    refused = await s.service.post(
        f"{PREFIX}/update", json={"message_id": human["id"], "text": "x"}
    )
    assert refused.status_code == 403


async def test_service_routes_need_the_relay_token_and_a_session(stack):
    s = stack
    bare = await client_for(
        create_service_app(
            s.settings,
            s.pool,
            build_service_router(s.bridge, s.store, s.settings.artifacts_base_url, s.orch),
        )
    )
    async with bare:
        assert (await bare.post(f"{PREFIX}/post", json={"text": "x"})).status_code == 401
        no_session = await bare.post(f"{PREFIX}/post", json={"text": "x"}, headers=AUTH)
        assert no_session.status_code == 400


@pytest.mark.critical
async def test_user_message_reaches_the_session_once_whether_by_event_or_poll(stack):
    s = stack
    await s.service.post(f"{PREFIX}/channel")
    message = user_says(s, "do the thing")
    assert (await s.owui.event(event(message)))["status"] == 200
    await s.owui.event(event(message))
    await s.inbound.poll_once()
    assert forwarded(s) == ["do the thing"]
    assert s.fake_orch.messages[1]["from_user"] is True


async def test_poll_is_the_backstop_for_a_lost_event_and_ignores_apps(stack):
    s = stack
    await s.service.post(f"{PREFIX}/post", json={"text": "agent words"})
    user_says(s, "missed event")
    await s.inbound.poll_once()
    assert forwarded(s) == ["missed event"]


async def test_a_failed_forward_is_retried_by_the_next_poll(stack):
    s = stack
    await s.service.post(f"{PREFIX}/channel")
    user_says(s, "retry me")
    s.fake_orch.fail_next("post_message", 503)
    await s.inbound.poll_once()
    assert forwarded(s) == []
    await s.inbound.poll_once()
    assert forwarded(s) == ["retry me"]


async def test_a_button_press_is_forwarded_and_acked(stack):
    s = stack
    await s.service.post(f"{PREFIX}/channel")
    reply = await s.owui.event(
        {
            "type": "channel.action",
            "channel": {"id": "ch-1"},
            "data": {"action_id": "go", "context": {"n": 1}},
        }
    )
    assert reply == {"status": 200, "data": {"type": "ack"}}
    assert forwarded(s) == ['[open webui button pressed] action_id=go context={"n": 1}']


async def test_registration_creates_the_app_once_and_connects_it(stack):
    s = stack
    s.settings.admin_token = type(s.settings.bot_token)("sk-admin")
    assert await s.rest.register_app() == "app-id-1"
    assert await s.rest.register_app() == "app-id-1"
    assert s.owui.calls.count("POST /api/v1/apps") == 1
    assert s.owui.calls.count("POST /api/v1/apps/app-id-1/connect") == 1


@pytest.mark.parametrize("value", [None, "instead"])
async def test_channel_is_refused_unless_the_session_has_openwebui_set(stack, value):
    s = stack
    s.fake_orch.sessions[s.session]["openwebui"] = value
    web = await s.web.get(
        f"/openwebui/api/sessions/{s.session}/channel",
        headers={"X-Forwarded-Email": "alice@example.test"},
    )
    service = await s.service.post(f"{PREFIX}/channel")
    if value is None:
        for resp in (web, service):
            assert resp.status_code == 403
            assert resp.json()["error"]["code"] == "openwebui_not_enabled"
        assert s.owui.channels == {}
    else:
        assert web.status_code == 200
        assert service.status_code == 200


async def test_service_channel_of_an_unknown_session_is_404(stack):
    s = stack
    s.fake_orch.remove_session(s.session)
    resp = await s.service.post(f"{PREFIX}/channel")
    assert resp.status_code == 404
