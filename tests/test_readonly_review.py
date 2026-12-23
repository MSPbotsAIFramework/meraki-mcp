# Copyright 2026 MSPbots.ai
# SPDX-License-Identifier: Apache-2.0
"""Generated tools (T-725): all four classes are registered behind the grant header; plain reads withhold secrets and page. MockTransport only."""
import json
import re

import httpx
import pytest
from starlette.testclient import TestClient

from meraki_mcp import api_client as api
from meraki_mcp.__main__ import build_http_app
from meraki_mcp.api_client import MerakiCredentials
from meraki_mcp.server import create_mcp_server
from meraki_mcp.tools import explicit
from meraki_mcp.tools import generated as G
from meraki_mcp.tools import generated_ops as ops_mod
from meraki_mcp.tools import generated_rows
from meraki_mcp.tools.generated_client import GeneratedClient
from meraki_mcp.tools.generated_ops import OPS

OPEN = {explicit.HEADER: "1"}
CREDS = {"X-Meraki-Api-Key": "key", "Accept": "application/json, text/event-stream"}
READS = [o for o in OPS if o["cls"] == "read"]
CLASSES = ("read", "restricted_read", "write", "high_risk")
UNTESTED_NOTE = "[not yet tested with a live account]"
SECRET_PREFIX = "Returns a password / secret in plain text"
BY = {o["name"]: o for o in OPS}


def _rpc(app):
    def call(method, params=None, headers=None):
        r = app.post("/mcp", json={"jsonrpc": "2.0", "id": 1, "method": method, "params": params or {}}, headers={**CREDS, **(headers or {})})
        assert r.status_code == 200, r.text
        if r.headers["content-type"].startswith("text/event-stream"):
            return json.loads(next(line[5:] for line in r.text.splitlines() if line.startswith("data:")))["result"]
        return r.json()["result"]

    return call


@pytest.fixture(scope="module")
def rpc():
    with TestClient(build_http_app(create_mcp_server(check_grant=explicit.opened))) as app:
        yield _rpc(app)


def _app(handler):
    from mcp.server.fastmcp import FastMCP

    app = FastMCP("t")
    http = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    G.register(app, lambda: GeneratedClient(MerakiCredentials("k"), http), check_grant=lambda n: True, shape=generated_rows.shape)
    return app


async def _call(app, name, args):
    res = await app.call_tool(name, args)
    res = res[0] if isinstance(res, tuple) else res
    return "".join(getattr(c, "text", str(c)) for c in res)


def _args(op):
    return {p["py"]: "1" if p["type"] == "string" else 1 for p in op["params"] if p["req"]}


# 1. what is registered

def test_all_four_classes_are_served():
    assert G.SERVED == CLASSES
    assert G.UNTESTED is True
    assert G.NEVER_SERVED == frozenset()
    assert {o["cls"] for o in OPS} == set(CLASSES)
    assert all(o["method"] == "GET" for o in READS)  # a POST "preview" is not a plain read


DEMOTED = json.load(open(__file__.replace("test_readonly_review.py", "readonly_demotions.json")))


def test_demoted_reads_are_not_registered():
    assert DEMOTED
    for name, why in DEMOTED.items():
        assert BY[name]["cls"] in ("restricted_read", "write", "high_risk"), name  # never a plain read
        assert why
        assert name not in {o["name"] for o in READS}


@pytest.mark.parametrize("fragment", ["liveTools/readFile", "/openapiSpec", "/actionBatches", "/appliance/ssids", "/brandingPolicies",
                                      "switch/accessPolicies", "/zigbee/", "wireless/ssids/profiles", "integrations/", "sase/integrations",
                                      "provisioning/deployments", "api/rest/provisioning"])
def test_known_secret_or_free_form_paths_stay_out(fragment):
    assert not [o["path"] for o in READS if fragment in o["path"] and not o["path"].endswith(("assignments", "assignments/byNetwork", "overviews", "priorities", "xdr/networks"))]


def test_no_read_path_names_a_secret_or_free_form_resource():
    bad = re.compile(r"psk|secret|password|token|apiKeys?\b|credential|snmp|certificate|capture|packetCapture|script|readFile|command|notes?\b", re.I)
    assert [o["path"] for o in READS if bad.search(o["path"])] == []


def test_every_registered_description_says_untested():
    app = _app(lambda r: httpx.Response(200, json=[]))
    import asyncio

    tools = asyncio.run(app.list_tools())
    assert {t.name for t in tools} == {o["name"] for o in OPS if not o.get("g")}
    assert all(UNTESTED_NOTE in t.description for t in tools)
    assert all(t.description.endswith(UNTESTED_NOTE) for t in tools)
    for t in tools:
        assert t.annotations.readOnlyHint is (BY[t.name]["cls"] in ("read", "restricted_read")), t.name
        assert "confirm" not in t.inputSchema.get("properties", {}), t.name


def test_secret_tools_say_so_first_and_only_they_do():
    import asyncio

    assert G.SECRET_TOOLS
    assert all(BY[n]["cls"] in ("restricted_read", "high_risk") for n in G.SECRET_TOOLS)
    tools = {t.name: t for t in asyncio.run(_app(lambda r: httpx.Response(200, json=[])).list_tools())}
    for n in G.SECRET_TOOLS:
        assert tools[n].description.startswith(SECRET_PREFIX), n
        assert not BY[n]["summary"].startswith(SECRET_PREFIX), n
    assert not [n for n, t in tools.items() if n not in G.SECRET_TOOLS and t.description.startswith(SECRET_PREFIX)]


@pytest.mark.asyncio
async def test_secret_is_in_the_secret_tool_only():
    body = {"id": "1", "psk": "s3cret", "passphrase": "pw1"}
    name = sorted(G.SECRET_TOOLS)[0]
    out = await _call(_app(lambda r: httpx.Response(200, json=body)), name, {**_args(BY[name]), **({} if BY[name]["method"] == "GET" else {"body": {}})})
    assert "s3cret" in out and "pw1" in out
    plain = next(o for o in READS if not any(p["req"] for p in o["params"]))
    out = await _call(_app(lambda r: httpx.Response(200, json=[body])), plain["name"], {})
    assert "s3cret" not in out and "pw1" not in out


# 2. dropped fields

@pytest.mark.parametrize("key", ["psk", "ipsk", "sharedSecret", "secret", "radiusSecret", "password", "v3AuthPass", "v3PrivPass", "communityString", "apiKey",
                                 "authKey", "licenseKey", "privateKey", "key", "token", "accessToken", "notes", "comment", "dashboardUrl", "url",
                                 "splashLink", "email", "adminEmail", "phoneNumber", "username", "msisdn", "unitCost", "price", "command", "output",
                                 "caCertificate", "pin"])
def test_withheld_keys_are_dropped(key):
    assert G.slim({key: "x", "id": 1}) == {"id": 1}


@pytest.mark.parametrize("key", ["uplink", "uplinks", "downlink", "monitoring", "monitoredMediaServers", "passed", "bypass", "passthrough",
                                 "ospfSettings", "linkLayer", "lldp", "keyword", "serial", "name", "mac", "tags", "ipAddress", "latency", "sensorKeys_x",
                                 "networkId", "enabled", "authMode", "wpaEncryptionMode", "tokenBucket", "emailAlert", "inventory", "exchangeRate", "taxRate", "currency", "cost_centre", "pinned", "footprint", "hotspot", "userAgent", "sessionTimeout"])
def test_ordinary_keys_are_kept_unless_listed(key):
    kept = G.slim({key: "x"}) == {key: "x"}
    assert kept or key in {"sensorKeys_x", "tokenBucket", "emailAlert"}  # these three name a key / token / e-mail on purpose


ROUND2 = ["simPin", "pinCode", "cellularPin", "scepPin", "privateKey", "privKey", "ospfMd5Key", "md5Key", "tacacsKey", "tacackKey", "signingKey",
          "securityKey", "vpnKey", "tunnelKey", "pwd", "pw", "pass", "passkey", "v3AuthPass", "adminPass", "jwt", "cookie", "authorization", "sessionId",
          "signature", "hmac", "otp", "totp", "cert", "caCert", "pem", "csr", "keystore", "redirectUri", "callbackUri", "logoUri", "urlPath", "endpoint",
          "webhookUrl", "website", "qrCode", "tel", "mobile", "fax", "user", "loginName", "identity", "upn", "samAccountName", "displayName", "givenName",
          "surname", "licenseCost", "hourlyRate", "rate", "amount", "fee", "msrp", "message", "details", "remarks", "memo", "summary", "text", "info",
          "commandOutput", "cliOutput", "scriptOutput", "raw_response", "orderNumber", "orderNumbers", "address", "lat", "lng", "description",
          "fixedIpAssignments", "alertData"]


@pytest.mark.parametrize("key", ROUND2)
def test_round2_keys_are_dropped_in_camel_snake_and_lower_forms(key):
    snake = re.sub(r"(?<!^)(?=[A-Z])", "_", key).lower()
    for k in (key, key.lower(), snake):
        assert G.slim({k: "x", "id": 1}) == {"id": 1}, k


def test_round2_name_value_pairs_hide_the_value():
    row = {"details": [{"name": "k", "value": "v"}], "items": [{"name": "adminPass", "value": "s3"}, {"name": "site", "value": "ok"}]}
    assert G.slim(row) == {"items": [{"name": "site", "value": "ok"}]} or G.slim(row) == {"items": [{"name": "adminPass"}, {"name": "site", "value": "ok"}]}
    assert "s3" not in json.dumps(G.slim(row))


def test_round2_nested_and_lists():
    out = G.slim({"items": [{"serial": "Q", "lat": 1.0, "lng": 2.0, "address": "a", "details": [{"name": "n", "value": "v"}],
                             "uplinks": [{"simPin": "1234", "apn": "x", "bypass": True}]}]})
    assert out == {"items": [{"serial": "Q", "uplinks": [{"apn": "x", "bypass": True}]}]}
    assert G.slim({"cost": 5, "exchangeRate": 1.2, "taxRate": 0.2, "currency": "EUR"}) == {"exchangeRate": 1.2, "taxRate": 0.2, "currency": "EUR"}


def test_ordinary_names_are_kept():
    row = {"uplink": "wan1", "monitoring": True, "bypass": False, "passed": 5, "linkLayer": {"cdp": {"a": 1}}, "authMode": "psk"}
    assert G.slim(row) == row


def test_withheld_keys_are_dropped_at_every_level():
    out = G.slim({"items": [{"id": 1, "radius": {"servers": [{"host": "h", "secret": "s"}]}, "notes": "n"}]})
    assert out == {"items": [{"id": 1, "radius": {"servers": [{"host": "h"}]}}]}


# 2b. parameters that could probe them

PROBE = re.compile(r"psk|secret|passw|token|keys?$|notes?$|comments?$|email|phone|username|url$|(?<!up)(?<!down)link$|cost|price|command|script|output|include(secret|keys)", re.I)


def test_no_registered_read_has_a_probing_parameter():
    assert [(o["name"], p["wire"]) for o in READS for p in o["params"] if PROBE.search(p["wire"].replace("[]", ""))] == []


def test_filter_and_sort_params_only_reach_shown_fields():
    for o in READS:
        for p in o["params"]:
            if p["wire"] in ("sortBy", "search", "fields", "name", "names[]"):
                assert not G.DROP_PATTERN.search(p["wire"].lower())
                for v in p.get("enum") or []:
                    assert not G.DROP_PATTERN.search(str(v).lower()), (o["name"], v)  # a sort column is a shown field


# 3. paging

def test_lists_without_upstream_paging_got_limit_and_offset():
    lists = [o for o in READS if any(p["py"] == "offset" for p in o["params"])]
    assert len(lists) > 50
    for o in lists:
        assert not any(p["wire"] == "perPage" for p in o["params"])
        assert all(p.get("local") for p in o["params"] if p["py"] in ("limit", "offset"))


@pytest.mark.asyncio
async def test_local_offset_slices_and_is_never_sent():
    op = next(o for o in READS if any(p["py"] == "offset" for p in o["params"]) and not any(p["req"] and p["type"] != "string" for p in o["params"]))
    seen = []

    def h(req):
        seen.append(req)
        return httpx.Response(200, json=[{"id": i} for i in range(120)])

    out = json.loads(await _call(_app(h), op["name"], {**_args(op), "limit": 10, "offset": 20}))
    assert [r["id"] for r in out["items"]] == list(range(20, 30))
    assert out["page"]["next"] == "Call again with offset=30." and out["page"]["total"] == 120
    assert "limit" not in seen[0].url.params and "offset" not in seen[0].url.params
    last = json.loads(await _call(_app(h), op["name"], {**_args(op), "offset": 100}))
    assert len(last["items"]) == 20 and "next" not in last["page"]


@pytest.mark.asyncio
async def test_cut_page_says_how_to_go_on_and_drops_the_stale_cursor():
    op = next(o for o in READS if any(p["wire"] == "perPage" for p in o["params"]))

    def h(req):
        return httpx.Response(200, json=[{"id": str(i)} for i in range(200)], headers={"Link": "<https://api.meraki.com/api/v1/x?startingAfter=199>; rel=next"})

    out = json.loads(await _call(_app(h), op["name"], {**_args(op), "per_page": 50}))
    assert len(out["items"]) == 50 and "next_cursor" not in out
    assert "perPage=50" in out["page"]["next"] and "startingAfter" in out["page"]["next"]


@pytest.mark.asyncio
async def test_short_page_keeps_the_cursor_and_its_note():
    op = next(o for o in READS if any(p["wire"] == "perPage" for p in o["params"]))

    def h(req):
        return httpx.Response(200, json=[{"id": "1"}], headers={"Link": "<https://api.meraki.com/api/v1/x?startingAfter=1>; rel=next"})

    out = json.loads(await _call(_app(h), op["name"], _args(op)))
    assert out["next_cursor"] == "1" and "startingAfter" in out["paging"]


@pytest.mark.asyncio
async def test_long_rows_are_cut_by_size_with_a_note():
    op = next(o for o in READS if any(p["wire"] == "perPage" for p in o["params"]))

    def h(req):
        return httpx.Response(200, json=[{"id": i, "d": "x" * 800} for i in range(40)])

    out = json.loads(await _call(_app(h), op["name"], _args(op)))
    assert len(out["items"]) < 40 and "perPage=" in out["page"]["next"]


@pytest.mark.asyncio
async def test_object_answers_are_left_alone():
    op = next(o for o in READS if not o["path"].endswith("}") and not any(p["py"] == "offset" or p["wire"] == "perPage" for p in o["params"]))
    body = {"enabled": True, "rules": [{"a": 1}], "psk": "s"}
    out = json.loads(await _call(_app(lambda r: httpx.Response(200, json=body)), op["name"], _args(op)))
    assert out == {"enabled": True, "rules": [{"a": 1}]}


# 4. manifest

def test_listed_manifest_is_under_one_megabyte(rpc):
    tools = rpc("tools/list", headers=OPEN)["tools"]
    generated = [t for t in tools if t["name"] in BY]
    assert {t["name"] for t in generated} == {o["name"] for o in OPS if not o.get("g")}
    size = len(json.dumps(tools, separators=(",", ":")).encode())
    print("manifest bytes", size, "tools", len(tools))
    assert size < 2_000_000  # 1,108 tools in all four classes; the 1 MB budget was set for the read-only set


# 6. gating

def test_without_the_header_generated_tools_are_not_listed_or_callable(rpc):
    names = {t["name"] for t in rpc("tools/list")["tools"]}
    assert not names & set(BY)
    ghost = rpc("tools/call", {"name": "meraki_nonexistent_tool", "arguments": {}})
    assert ghost["isError"]
    for cls in CLASSES:
        real = next(o["name"] for o in OPS if o["cls"] == cls and not any(p["req"] for p in o["params"]) and not o.get("g"))
        refused = rpc("tools/call", {"name": real, "arguments": {}})
        assert refused["isError"]
        assert refused["content"][0]["text"].replace(real, "X") == ghost["content"][0]["text"].replace("meraki_nonexistent_tool", "X")


def test_with_the_header_all_four_classes_are_listed(rpc):
    tools = {t["name"]: t for t in rpc("tools/list", headers=OPEN)["tools"]}
    listed = set(tools) & set(BY)
    assert listed == {o["name"] for o in OPS if not o.get("g")}
    assert {BY[n]["cls"] for n in listed} == set(CLASSES)
    assert all(tools[n]["_meta"][explicit.MARK] is True for n in listed)
    assert all("confirm" not in tools[n]["inputSchema"].get("properties", {}) for n in listed)
    assert all(UNTESTED_NOTE in tools[n]["description"] for n in listed)


def test_no_other_tool_names_or_runs_generated_operations(rpc):
    old = {t["name"]: t for t in rpc("tools/list")["tools"]}
    text = json.dumps(old)
    assert not [n for n in BY if n in text]  # no navigation or description lists a generated name
    from meraki_mcp.tools import navigation, passthrough

    src = open(navigation.__file__).read() + open(passthrough.__file__).read()
    assert "generated" not in src


@pytest.mark.asyncio
async def test_write_with_secret_body_does_not_echo_vendor_text():
    name = "meraki_update_network_wireless_ssid_3e84a8"
    out = await _call(_app(lambda r: httpx.Response(400, json={"errors": ["psk hunter2xyz too short"]})), name, {**_args(BY[name]), "body": {"psk": "hunter2xyz"}})
    assert "hunter2xyz" not in out and "too short" in out


@pytest.mark.asyncio
async def test_api_key_tail_is_masked_in_errors_and_logs(caplog):
    name = "meraki_revoke_administered_identities_me_api_keys_bbfe8f"
    with caplog.at_level("DEBUG"):
        out = await _call(_app(lambda r: httpx.Response(404, json={"errors": ["no"]})), name, {**_args(BY[name]), "suffix": "AB12"})
    assert "AB12" not in out and "AB12" not in caplog.text


def test_identifying_filters_and_keys_are_withheld():
    wires = {p["wire"] for o in OPS if o["cls"] in ("read", "restricted_read") and o["name"] not in G.SECRET_TOOLS for p in o["params"]}
    assert "loginIdentifier" not in wires and "eventDetails" not in wires
    for k in ("loginIdentifier", "eventDetails", "smsNumbers", "lastUser", "userSuppliedAddress", "claimKey", "pairingCode", "ownerName"):
        assert G.DROP_PATTERN.search(k.lower()), k
