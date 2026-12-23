# Copyright 2026 MSPbots.ai
# SPDX-License-Identifier: Apache-2.0
"""Generated tools shipped switched off, over HTTP as a gateway or the Context Engine calls this server."""
import json

import httpx
import pytest
from starlette.testclient import TestClient

from meraki_mcp.__main__ import build_http_app
from meraki_mcp.server import create_mcp_server
from meraki_mcp.tools import explicit
from meraki_mcp.tools.generated_ops import OPS

OPEN = {explicit.HEADER: "1"}
CREDS = {"X-Meraki-Api-Key": "key", "Accept": "application/json, text/event-stream"}
NEW = {op["name"] for op in OPS if not op.get("g")}
CLASSES = ("read", "restricted_read", "write", "high_risk")


def _rpc_client(app, sent):
    def call(method, params=None, headers=None):
        r = app.post(
            "/mcp",
            json={"jsonrpc": "2.0", "id": 1, "method": method, "params": params or {}},
            headers={**CREDS, **(headers or {})},
        )
        assert r.status_code == 200, r.text
        if r.headers["content-type"].startswith("text/event-stream"):  # this server answers as an event stream
            data = next(line[5:] for line in r.text.splitlines() if line.startswith("data:"))
            return json.loads(data)["result"]
        return r.json()["result"]

    call.sent = sent
    return call


@pytest.fixture
def rpc(monkeypatch):
    sent = []

    async def send(client, request, **kw):
        sent.append(request)
        return httpx.Response(200, json=[], request=request)

    monkeypatch.setattr(httpx.AsyncClient, "send", send)
    with TestClient(build_http_app(create_mcp_server(check_grant=explicit.opened))) as app:
        yield _rpc_client(app, sent)


@pytest.fixture
def before(monkeypatch):
    """The tool list of the server as it was before the switch: no check_grant, so no generated tool at all."""
    with TestClient(build_http_app(create_mcp_server())) as app:
        yield _rpc_client(app, [])


def tools(result):
    return {t["name"]: t for t in result["tools"]}


def test_listed_only_with_the_header(rpc, before):
    original = tools(before("tools/list"))
    plain = tools(rpc("tools/list"))
    assert plain == original  # without the header the list is exactly what it was
    after = tools(rpc("tools/list", headers=OPEN))
    new = set(after) - set(plain)
    assert new == NEW
    assert {op["cls"] for op in OPS if op["name"] in new} == set(CLASSES)
    assert all(after[n]["_meta"][explicit.MARK] is True for n in new)
    assert {n: after[n] for n in plain} == plain  # the tools in use are listed exactly as before


def test_a_generated_tool_is_refused_without_the_header(rpc):
    name = next(op["name"] for op in OPS if op["cls"] == "read" and op["method"] == "GET" and not any(p["req"] for p in op["params"]))
    refused = rpc("tools/call", {"name": name, "arguments": {}})
    assert refused["isError"] and "Unknown tool" in refused["content"][0]["text"]
    assert not rpc.sent  # nothing reached the vendor
    ok = rpc("tools/call", {"name": name, "arguments": {}}, OPEN)
    assert not ok.get("isError")
    assert len(rpc.sent) == 1


@pytest.mark.parametrize("cls", CLASSES)
def test_every_class_is_hidden_and_refused_like_a_missing_tool_without_the_header(rpc, cls):
    names = [op["name"] for op in OPS if op["cls"] == cls and not op.get("g")]
    assert names
    assert not set(names) & set(tools(rpc("tools/list")))
    assert set(names) <= set(tools(rpc("tools/list", headers=OPEN)))
    ghost = rpc("tools/call", {"name": "meraki_nonexistent_tool", "arguments": {}})
    for name in names[:50]:
        refused = rpc("tools/call", {"name": name, "arguments": {}})
        assert refused["isError"]
        assert refused["content"][0]["text"].replace(name, "X") == ghost["content"][0]["text"].replace("meraki_nonexistent_tool", "X")
    assert not rpc.sent  # nothing reached the vendor


def test_a_change_tool_runs_with_the_header_alone(rpc):
    op = next(o for o in OPS if o["cls"] == "write" and not o.get("g") and not any(p["req"] for p in o["params"]) and o["method"] in ("POST", "PUT"))
    assert "confirm" not in {p["py"] for p in op["params"]}
    res = rpc("tools/call", {"name": op["name"], "arguments": {"body": {}}}, OPEN)
    assert not res.get("isError"), res
    assert len(rpc.sent) == 1 and rpc.sent[0].method == op["method"]
