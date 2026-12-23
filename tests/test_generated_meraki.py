"""Meraki specifics of the generated tools: wire format, paging cursor, retries, grant gate. MockTransport only, no network."""
import json

import httpx
import pytest

from meraki_mcp.api_client import MerakiCredentials
from meraki_mcp.server import _credentials_var, create_mcp_server
from meraki_mcp.tools import generated as G
from meraki_mcp.tools.generated_client import GeneratedClient
from meraki_mcp.tools.generated_ops import OPS

BY = {o["name"]: o for o in OPS}


def _app(handler, grant=lambda n: True):
    from mcp.server.fastmcp import FastMCP

    app = FastMCP("t")
    http = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    G.register(app, lambda: GeneratedClient(MerakiCredentials("k"), http), check_grant=grant, served=("read", "restricted_read", "write", "high_risk"))
    return app


def _name(method, path):
    return next(o["name"] for o in OPS if o["method"] == method and o["path"] == path)


@pytest.fixture(autouse=True)
def _no_sleep(monkeypatch):
    import asyncio

    async def fast(*a, **k):
        return None

    monkeypatch.setattr(asyncio, "sleep", fast)


@pytest.mark.asyncio
async def test_array_query_uses_bracket_wire_format_and_bearer_auth():
    seen = []

    def h(req):
        seen.append(req)
        return httpx.Response(200, json=[{"id": 1}])

    name = _name("GET", "/organizations/{organizationId}/devices/statuses/overview") if False else next(
        o["name"] for o in OPS if o["method"] == "GET" and any(p["loc"] == "query" and p["type"] == "array" and p["item"] == "string" for p in o["params"]) and o["cls"] != "write")
    op = BY[name]
    arr = next(p for p in op["params"] if p["loc"] == "query" and p["type"] == "array" and p["item"] == "string")
    args = {p["py"]: "x1" for p in op["params"] if p["req"] and p["type"] == "string"}
    args.update({p["py"]: 3 for p in op["params"] if p["req"] and p["type"] == "integer"})
    args[arr["py"]] = ["a", "b"]
    out = await (_app(h)).call_tool(name, args)
    assert seen[0].url.params.get_list(arr["wire"]) == ["a", "b"] and arr["wire"].endswith("[]")
    assert seen[0].headers["authorization"] == "Bearer k"
    assert out


@pytest.mark.asyncio
async def test_link_header_cursor_is_returned():
    name = _name("GET", "/organizations/{organizationId}/networks")

    def h(req):
        return httpx.Response(200, json=[{"id": "N_1"}], headers={"Link": '<https://api.meraki.com/api/v1/organizations/1/networks?startingAfter=N_1>; rel=next'})

    res = await _app(h).call_tool(name, {"organization_id": "1"})
    text = "".join(getattr(c, "text", str(c)) for c in (res[0] if isinstance(res, tuple) else res))
    assert json.loads(text)["next_cursor"] == "N_1"


@pytest.mark.asyncio
async def test_write_never_resent():
    name = _name("DELETE", "/networks/{networkId}")
    calls = []

    def h(req):
        calls.append(req)
        return httpx.Response(500, json={"errors": ["boom"]})

    res = await _app(h).call_tool(name, {"network_id": "N_1"})
    assert len(calls) == 1 and "upstream_error" in str(res)
    calls.clear()

    def h429(req):
        calls.append(req)
        return httpx.Response(429 if len(calls) < 3 else 200, json={}, headers={"Retry-After": "0"})

    await _app(h429).call_tool(name, {"network_id": "N_1"})
    assert len(calls) == 1


@pytest.mark.asyncio
async def test_json_body_and_put_method():
    name = _name("PUT", "/networks/{networkId}/appliance/vlans/settings")
    seen = []

    def h(req):
        seen.append(req)
        return httpx.Response(200, json={"vlansEnabled": True})

    await _app(h).call_tool(name, {"network_id": "N_1", "body": {"vlansEnabled": True}})
    assert seen[0].method == "PUT" and seen[0].url.path == "/api/v1/networks/N_1/appliance/vlans/settings"
    assert json.loads(seen[0].content) == {"vlansEnabled": True}


@pytest.mark.asyncio
async def test_server_registers_no_generated_tool_without_grant_and_all_with_it():
    base = {t.name for t in await create_mcp_server().list_tools()}
    assert not (base & set(BY))
    granted = await create_mcp_server(check_grant=lambda n: n in BY).list_tools()
    names = {t.name for t in granted}
    assert {n for n, o in BY.items() if not o.get("g")} <= names  # all four classes
    assert {BY[n]["cls"] for n in names & set(BY)} == {"read", "restricted_read", "write", "high_risk"}
    assert all(t.meta["requiresExplicitGrant"] is True for t in granted if t.name in BY)
    assert all("confirm" not in t.inputSchema.get("properties", {}) for t in granted if t.name in BY)


def test_secret_tools_are_generated_and_marked():
    assert G.NEVER_SERVED == frozenset()
    oids = {o["oid"] for o in OPS}
    for oid in ("getNetworkWirelessSsidIdentityPsks", "createNetworkWirelessSsidIdentityPsk", "createDeviceApplianceVmxAuthenticationToken",
                "generateAdministeredIdentitiesMeApiKeys"):
        assert oid in oids, oid
    secret = [o for o in OPS if o["name"] in G.SECRET_TOOLS]
    assert secret and all(o["cls"] in ("restricted_read", "high_risk") for o in secret)
    assert not any(o["summary"].startswith("Returns a password") for o in secret)  # generated.py adds the note
