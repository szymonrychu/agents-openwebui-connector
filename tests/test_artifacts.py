"""Bundles and attachments: versions, nesting, content types, capability URLs."""

import base64

import pytest
from conftest import b64
from stack import Stack  # noqa: F401

from agents_openwebui_connector.api.service import PREFIX

pytestmark = pytest.mark.critical

BUNDLE = [
    {"path": "index.html", "text": '<script src="js/app.js"></script><iframe src="pages/a.html">'},
    {"path": "js/app.js", "text": "console.log(1)"},
    {"path": "css/site.css", "text": "body{}"},
    {"path": "pages/a.html", "text": '<link rel="stylesheet" href="../css/site.css">'},
    {"path": "img/p.png", "base64": b64(b"\x89PNG-bytes")},
]


def path_of(url: str) -> str:
    return "/" + url.split("/", 3)[3]


async def test_a_nested_bundle_is_served_by_relative_path_with_content_types(stack):
    s = stack
    up = (await s.service.post(f"{PREFIX}/artifact", json={"name": "demo", "files": BUNDLE})).json()
    assert up["version"] == 1
    assert up["url"].startswith("https://artifacts.example.test/a/")
    base = path_of(up["url"]).rsplit("/", 1)[0]
    expected = {
        "index.html": "text/html; charset=utf-8",
        "js/app.js": "text/javascript; charset=utf-8",
        "css/site.css": "text/css; charset=utf-8",
        "pages/a.html": "text/html; charset=utf-8",
        "img/p.png": "image/png",
    }
    for path, content_type in expected.items():
        got = await s.artifacts.get(f"{base}/{path}")
        assert got.status_code == 200, path
        assert got.headers["content-type"] == content_type
        assert got.headers["x-content-type-options"] == "nosniff"
    assert (await s.artifacts.get(f"{base}/")).text.startswith("<script")
    assert (await s.artifacts.get(f"{base}/img/p.png")).content == b"\x89PNG-bytes"
    assert (await s.artifacts.get(base)).status_code == 307


async def test_a_new_upload_is_a_new_version_on_the_same_token_and_old_versions_stay(stack):
    s = stack
    first = (
        await s.service.post(f"{PREFIX}/artifact", json={"name": "demo", "files": BUNDLE})
    ).json()
    changed = [{"path": "index.html", "text": "v2"}]
    second = (
        await s.service.post(f"{PREFIX}/artifact", json={"name": "demo", "files": changed})
    ).json()
    assert second["version"] == 2
    assert path_of(first["url"]).split("/")[2] == path_of(second["url"]).split("/")[2]
    assert (await s.artifacts.get(path_of(first["url"]))).text.startswith("<script")
    assert (await s.artifacts.get(path_of(second["url"]))).text == "v2"


async def test_the_upload_is_announced_in_the_channel_with_its_link(stack):
    s = stack
    up = (
        await s.service.post(
            f"{PREFIX}/artifact", json={"name": "demo", "title": "Report", "files": BUNDLE}
        )
    ).json()
    posted = s.owui.channels["ch-1"][-1]["content"]
    assert "Report" in posted and up["url"] in posted
    quiet = await s.service.post(
        f"{PREFIX}/artifact", json={"name": "q", "files": BUNDLE, "announce": False}
    )
    assert "message_id" not in quiet.json()
    assert len(s.owui.channels["ch-1"]) == 1


@pytest.mark.parametrize("path", ["../x.html", "/abs.html", "a//b.html", "a/./b.html", "a\\b.html"])
async def test_unclean_paths_are_refused(stack, path):
    body = {
        "name": "demo",
        "files": [{"path": path, "text": "x"}, {"path": "index.html", "text": "y"}],
    }
    refused = await stack.service.post(f"{PREFIX}/artifact", json=body)
    assert refused.status_code == 422


async def test_bad_bundles_are_refused(stack):
    s = stack
    post = lambda body: s.service.post(f"{PREFIX}/artifact", json=body)  # noqa: E731
    assert (
        await post({"name": "d", "files": [{"path": "a.html", "text": "x"}]})
    ).status_code == 422
    both = {"path": "index.html", "text": "x", "base64": b64(b"x")}
    assert (await post({"name": "d", "files": [both]})).status_code == 422
    dup = [{"path": "index.html", "text": "x"}] * 2
    assert (await post({"name": "d", "files": dup})).status_code == 422
    big = [{"path": "index.html", "text": "x" * (s.settings.max_bundle_bytes + 1)}]
    assert (await post({"name": "d", "files": big})).status_code == 413


async def test_unknown_tokens_versions_and_traversal_are_404(stack):
    s = stack
    up = (await s.service.post(f"{PREFIX}/artifact", json={"name": "demo", "files": BUNDLE})).json()
    base = path_of(up["url"]).rsplit("/", 1)[0]
    assert (await s.artifacts.get("/a/nope/1/index.html")).status_code == 404
    assert (await s.artifacts.get(f"{base[:-1]}9/index.html")).status_code == 404
    assert (await s.artifacts.get(f"{base}/%2e%2e/1/index.html")).status_code == 404
    assert (await s.artifacts.get(f"{base}/missing.html")).status_code == 404


async def test_an_attachment_is_a_download_link_posted_to_the_channel(stack):
    s = stack
    data = base64.b64encode(b"%PDF-bytes").decode()
    res = (
        await s.service.post(
            f"{PREFIX}/attach", json={"name": "my report.pdf", "base64": data, "message": "Here"}
        )
    ).json()
    got = await s.artifacts.get(path_of(res["url"]))
    assert got.content == b"%PDF-bytes"
    assert got.headers["content-type"] == "application/pdf"
    assert got.headers["content-disposition"].startswith("attachment;")
    assert res["url"] in s.owui.channels["ch-1"][-1]["content"]
    assert s.owui.channels["ch-1"][-1]["content"].startswith("Here")


async def test_artifact_responses_carry_a_csp_that_keeps_scripts_and_blocks_cross_origin_fetch(
    stack,
):
    s = stack
    up = (await s.service.post(f"{PREFIX}/artifact", json={"name": "demo", "files": BUNDLE})).json()
    csp = (await s.artifacts.get(path_of(up["url"]))).headers["content-security-policy"]
    assert "connect-src 'self'" in csp and "frame-ancestors *" in csp
    assert "'unsafe-inline'" in csp and "default-src 'self'" in csp
    for d in ("script-src", "style-src", "img-src", "font-src", "media-src", "frame-src"):
        assert any(x.strip().startswith(d) and " https:" in x for x in csp.split(";"))
    assert "form-action 'self'" in csp


async def test_a_huge_version_is_refused_not_a_server_error(stack):
    s = stack
    up = (await s.service.post(f"{PREFIX}/artifact", json={"name": "demo", "files": BUNDLE})).json()
    token = path_of(up["url"]).split("/")[2]
    assert (await s.artifacts.get(f"/a/{token}/99999999999/index.html")).status_code == 422
    assert (await s.artifacts.get(f"/a/{token}/0/index.html")).status_code == 422


@pytest.mark.parametrize("content_type", ["text/html\r\nX-Evil: 1", "nonsense", "a/b c", "text/"])
async def test_a_malformed_content_type_is_refused(stack, content_type):
    s = stack
    file = {"path": "index.html", "text": "x", "content_type": content_type}
    res = await s.service.post(f"{PREFIX}/artifact", json={"name": "d", "files": [file]})
    assert res.status_code == 422
    res = await s.service.post(
        f"{PREFIX}/attach", json={"name": "a.txt", "text": "x", "content_type": content_type}
    )
    assert res.status_code == 422


async def test_a_valid_content_type_with_parameters_is_kept(stack):
    s = stack
    file = {"path": "index.html", "text": "x", "content_type": "text/html; charset=utf-8"}
    up = (await s.service.post(f"{PREFIX}/artifact", json={"name": "d", "files": [file]})).json()
    got = await s.artifacts.get(path_of(up["url"]))
    assert got.headers["content-type"] == "text/html; charset=utf-8"


async def test_an_oversized_request_body_is_refused_before_parsing(stack):
    s = stack
    limit = s.settings.max_request_bytes
    junk = b'{"name":"d","files":[],"pad":"' + b"x" * limit + b'"}'
    for path in ("artifact", "attach"):
        res = await s.service.post(
            f"{PREFIX}/{path}", content=junk, headers={"Content-Type": "application/json"}
        )
        assert res.status_code == 413
    ok = await s.service.post(f"{PREFIX}/artifact", json={"name": "d", "files": BUNDLE})
    assert ok.status_code == 200


async def test_a_streamed_oversized_body_without_content_length_is_refused(stack):
    s = stack

    async def chunks():
        yield b'{"name":"d","pad":"'
        yield b"x" * (s.settings.max_request_bytes + 1)

    res = await s.service.post(
        f"{PREFIX}/artifact", content=chunks(), headers={"Content-Type": "application/json"}
    )
    assert res.status_code == 413


async def test_a_non_uuid_session_header_is_a_400(stack):
    s = stack
    res = await s.service.post(
        f"{PREFIX}/post", json={"text": "hi"}, headers={"X-Orch-Session": "not-a-uuid"}
    )
    assert res.status_code == 400
