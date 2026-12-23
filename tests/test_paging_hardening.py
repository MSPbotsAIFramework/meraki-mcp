"""Paging, pair hiding, truncation hints, non-JSON answers (T-725 round 2). MockTransport only."""
import json

import httpx
import pytest

from meraki_mcp import api_client as api
from meraki_mcp.api_client import MerakiCredentials
from meraki_mcp.tools import generated as G
from meraki_mcp.tools import generated_rows as R
from meraki_mcp.tools.generated_client import GeneratedClient

READS = [o for o in G.OPS if o["cls"] == "read" and o["name"] not in ()]
PAGED = [o for o in READS if any(p["wire"] == "perPage" for p in o["params"])]
LOCAL = [o for o in READS if any(p.get("local") for p in o["params"])]
UNPAGED = [o for o in READS if not any(p["wire"] == "perPage" for p in o["params"])]


def _app(handler):
    from mcp.server.fastmcp import FastMCP

    app = FastMCP("t")
    http = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    G.register(app, lambda: GeneratedClient(MerakiCredentials("k"), http), check_grant=lambda n: True, shape=R.shape, guard=R.guard)
    R.set_schema_limits(app)
    return app


async def _call(app, name, args):
    res = await app.call_tool(name, args)
    res = res[0] if isinstance(res, tuple) else res
    return "".join(getattr(c, "text", str(c)) for c in res)


def _args(op):
    return {p["py"]: "1" if p["type"] == "string" else 1 for p in op["params"] if p["req"]}


def _per_page(op):
    return next(p for p in op["params"] if p["wire"] == "perPage")


# (A) pair hiding on the whole answer

def test_pairs_hidden_over_whole_dict_and_name_variants():
    data = {
        "settings": [{"name": "API-Key", "value": "s1"}, {"name": "Pass word", "display": "s2"}, {"fieldName": "adminPassword", "data": "s3"}],
        "one": {"key": "sharedSecret", "val": "s4", "text": "s5", "values": ["s6"]},
        "two": {"setting": "snmp community", "settingValue": "s7", "currentValue": "s8", "stringValue": "s9"},
        "ok": {"name": "Site", "value": "visible", "title": "Lobby"},
    }
    text = R.shape({"params": [], "name": "x"}, {}, data)
    for leak in ("s1", "s2", "s3", "s4", "s5", "s6", "s7", "s8", "s9"):
        assert leak not in text, leak
    assert "visible" in text


@pytest.mark.asyncio
async def test_pairs_hidden_when_list_is_paged():
    op = PAGED[0]
    rows = [{"id": i, "pad": "x" * 600} for i in range(120)]
    body = {"items": rows, "meta": {"name": "apiKey", "value": "LEAK1"}, "setting": "ssid password", "value": "LEAK2"}

    def h(req):
        return httpx.Response(200, json=body)

    out = await _call(_app(h), op["name"], {**_args(op), "per_page": 50})
    assert "LEAK1" not in out and "LEAK2" not in out
    assert "page" in json.loads(out)


# (B) paging bounds refused, schema advertises them

@pytest.mark.asyncio
async def test_per_page_above_cap_or_below_min_is_refused_before_request():
    seen = []

    def h(req):
        seen.append(req)
        return httpx.Response(200, json=[])

    op = PAGED[0]
    lo, hi = R._page_range(_per_page(op))
    assert hi <= 50
    app = _app(h)
    for bad in (hi + 1, 1000, 0, -1, lo - 1):
        out = json.loads(await _call(app, op["name"], {**_args(op), "per_page": bad}))
        assert out["error"]["code"] == "invalid_argument"
    assert not seen
    await _call(app, op["name"], {**_args(op), "per_page": hi})
    assert len(seen) == 1


def test_every_per_page_description_and_schema_says_max_50():
    app = _app(lambda r: httpx.Response(200, json=[]))
    tools = app._tool_manager._tools
    for op in PAGED:
        p = _per_page(op)
        lo, hi = R._page_range(p)
        assert hi <= 50 and f"{lo} - {hi}" in p["desc"] and "50" in p["desc"]
        spec = tools[op["name"]].parameters["properties"][p["py"]]
        ints = [t for t in (spec, *spec.get("anyOf", [])) if t.get("type") == "integer"]
        assert ints and ints[0]["minimum"] == lo and ints[0]["maximum"] == hi


@pytest.mark.asyncio
async def test_local_limit_offset_refused_not_clamped():
    seen = []

    def h(req):
        seen.append(req)
        return httpx.Response(200, json=[{"id": i} for i in range(10)])

    op = LOCAL[0]
    app = _app(h)
    for bad in ({"limit": 0}, {"limit": -3}, {"limit": 51}, {"offset": -1}):
        out = json.loads(await _call(app, op["name"], {**_args(op), **bad}))
        assert out["error"]["code"] == "invalid_argument", bad
    assert not seen
    ok = json.loads(await _call(app, op["name"], {**_args(op), "limit": 5, "offset": 0}))
    assert len(ok["items"]) == 5


# (C) truncation always says how to go on

@pytest.mark.asyncio
async def test_single_huge_row_and_oversize_dict_and_nested_lists_give_hints():
    op = UNPAGED[0]
    names = R._filters(op)
    huge_row = [{"id": 1, "blob": ["x" * 500 for _ in range(50)] + [{"k": "y" * 500}] * 30}]
    for payload in (
        [{"id": 1, **{f"f{i}": "z" * 590 for i in range(60)}}],  # one row, too long
        {"big": {f"k{i}": "z" * 590 for i in range(60)}},  # dict over 24000 chars
        [{"id": 1, "nested": list(range(80))}],  # nested list over 50
        {"rows": [{"id": 1, "nested": list(range(80))}]},
        huge_row,
    ):
        out = R.shape(op, {}, payload)
        assert out is not None
        parsed = json.loads(out)
        assert "hint" in out or "_hint" in out, out[:300]
        text = json.dumps(parsed)
        assert "Narrow" in text or "no filters" in text
        for banned in ("networkIds", "serials", "timespan"):
            if banned not in names:
                assert banned not in text


def test_hint_names_only_real_filters():
    for op in UNPAGED[:40]:
        text = R._narrow(op)
        for n in R._filters(op):
            assert n in text
        for p in op["params"]:
            if p["py"] in ("limit", "offset", "per_page", "starting_after"):
                assert p["py"] not in text.replace("lower per_page", "")
    noparam = {"name": "x", "params": [{"py": "network_id", "wire": "networkId", "loc": "path", "req": True, "type": "string"}]}
    assert "no filters" in R._narrow(noparam)


# (D) non-JSON answers and error bodies

def _client(handler):
    return api.MerakiClient(MerakiCredentials("k"), httpx.AsyncClient(transport=httpx.MockTransport(handler)), generated=True)


@pytest.mark.asyncio
async def test_non_json_read_is_not_echoed():
    page = await _client(lambda r: httpx.Response(200, text="SECRET-BODY " * 100)).request("GET", "x")
    assert "SECRET-BODY" not in json.dumps(page.data) and "raw_response" not in json.dumps(page.data)


@pytest.mark.asyncio
async def test_long_error_text_is_short():
    with pytest.raises(api.MerakiError) as e:
        await _client(lambda r: httpx.Response(400, text="E" * 5000)).request("GET", "x")
    assert len(e.value.message) < 300
    with pytest.raises(api.MerakiError) as e:
        await _client(lambda r: httpx.Response(400, json={"errors": ["E" * 5000]})).request("GET", "x")
    assert len(e.value.message) < 400


# (E) writes

@pytest.mark.asyncio
@pytest.mark.parametrize("method", ["POST", "PUT"])
async def test_empty_or_non_json_200_write_may_have_executed(method):
    for resp in (httpx.Response(200), httpx.Response(200, text="OK")):
        seen = []

        def h(req, resp=resp):
            seen.append(req)
            return resp

        with pytest.raises(api.MerakiError) as e:
            await _client(h).request(method, "x", body={"a": 1})
        env = json.loads(e.value.to_envelope())["error"]
        assert len(seen) == 1 and env["retryable"] is False and "may already have been carried out" in env["message"]


@pytest.mark.asyncio
async def test_204_delete_and_json_write_stay_success():
    assert (await _client(lambda r: httpx.Response(204)).request("DELETE", "x")).data is None
    assert (await _client(lambda r: httpx.Response(200, json={"id": 1})).request("POST", "x", body={})).data == {"id": 1}


@pytest.mark.asyncio
@pytest.mark.parametrize("method", ["POST", "PUT", "DELETE"])
async def test_408_write_is_upstream_error(method):
    with pytest.raises(api.MerakiError) as e:
        await _client(lambda r: httpx.Response(408, text="slow")).request(method, "x")
    env = json.loads(e.value.to_envelope())["error"]
    assert env["code"] == "upstream_error" and env["retryable"] is False and "may already" in env["message"]
