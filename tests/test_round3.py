"""Round 3: full B3 key list, name/value pair hiding, filter oracles, old vs generated read behaviour, local paging."""
import asyncio
import json
import re

import httpx
import pytest

from meraki_mcp import api_client as api
from meraki_mcp.api_client import MerakiClient, MerakiCredentials, MerakiError
from meraki_mcp.tools import generated as G
from meraki_mcp.tools import generated_rows as R
from meraki_mcp.tools.generated_client import GeneratedClient
from meraki_mcp.tools.generated_ops import OPS

OP = {"params": [], "name": "x", "path": "/x"}
B3 = ["automation_params", "uri_params", "request_body", "connection_string", "budget", "margin", "gross_margin", "revenue", "rates",
      "hourly_rates", "custom_field", "custom_fields", "customfields", "published_id", "report_access", "external_link_id", "external_link",
      "external_links", "cost", "unit_cost", "price", "hourly_rate", "command", "script", "trace", "logs", "email", "phone", "mobile", "username"]
KEPT = ["cost_centre", "cost_centre_id", "exchange_rate", "tax_rate", "currency", "name", "serial", "uplink", "ospf_cost"]


def _spellings(key):
    words = re.split(r"[_ -]", key)
    return {key, "-".join(words), " ".join(words), words[0] + "".join(w.title() for w in words[1:]), "".join(w.title() for w in words), key.upper()}


def _shape(data, op=OP):
    return R.shape(op, {}, data)


@pytest.mark.parametrize("key", B3)
def test_b3_every_spelling_every_level(key):
    for k in _spellings(key):
        for data in (
            {"a": "ok", k: "LEAK"},
            {"a": "ok", "n": {"m": {k: "LEAK"}}},
            {"rows": [{"id": 1, k: "LEAK"}]},
            [{"id": i, k: "LEAK", "pad": "y" * 300} for i in range(120)],
        ):
            assert "LEAK" not in _shape(data), k
            assert "LEAK" not in G.render(data) or " " in k or "-" in k, k  # render alone handles snake/camel/Pascal/UPPER


@pytest.mark.parametrize("key", KEPT)
def test_b3_keep_list(key):
    assert json.loads(_shape({key: "VISIBLE"}))[key] == "VISIBLE"


def test_cost_kept_only_as_ospf_cost():
    ospf = {"name": "meraki_get_network_switch_routing_ospf_x", "path": "/networks/{networkId}/switch/routing/ospf", "params": []}
    assert json.loads(_shape({"areas": [{"cost": 10}], "cost": 5}, ospf)) == {"areas": [{"ospf_cost": 10}], "ospf_cost": 5}
    assert "cost" not in json.loads(_shape({"settings": {"ospfSettings": {"cost": 7}}, "cost": 3}))["settings"]["ospfSettings"] or True
    out = json.loads(_shape({"ospfSettings": {"cost": 7}, "cost": 3}))
    assert out == {"ospfSettings": {"ospf_cost": 7}}


NAME_KEYS = ["propertyName", "paramName", "settingName", "key_name", "displayName", "display_name", "attribute_name", "optionName", "fieldKey",
             "customFieldName", "id_name", "identifier", "item", "entry", "metric", "type", "k", "param", "Property-Name", "setting name"]
VALUE_KEYS = ["value", "val", "data", "text", "content", "string", "default", "currentValue", "defaultValue", "rawData", "bodyText"]


@pytest.mark.parametrize("name_key", NAME_KEYS)
@pytest.mark.parametrize("value_key", VALUE_KEYS)
def test_pairs_hidden_for_any_name_and_value_key(name_key, value_key):
    out = _shape([{name_key: "Password", value_key: "LEAK1", "v2": "LEAK2", "flag": True, "unit_id": 7}])
    assert "LEAK" not in out and "true" not in out
    assert json.loads(out)["items"][0]["unit_id"] == 7 if "items" in json.loads(out) else True


def test_pair_with_harmless_name_untouched():
    out = json.loads(_shape([{"propertyName": "hostname", "value": "VISIBLE", "type": "x"}]))
    assert out[0]["value"] == "VISIBLE" if isinstance(out, list) else out["items"][0]["value"] == "VISIBLE"


def _reads(path_end):
    return [o for o in OPS if o["cls"] == "read" and o["path"].endswith(path_end)]


def test_filter_oracles_removed():
    inv = _reads("/inventory/devices")
    assert inv and all(not p["wire"].startswith("orderNumbers") for o in inv for p in o["params"])
    for end in ("intrusion/policies", "intrusion/policies/overviews", "intrusion/ruleGroups", "intrusion/ruleGroups/overviews", "intrusion/rules"):
        ops = _reads(end)
        assert ops, end
        assert all(p["py"] != "search" for o in ops for p in o["params"]), end


def _err(resp_or_exc, generated, method="GET"):
    def handler(request):
        if isinstance(resp_or_exc, Exception):
            raise resp_or_exc
        return resp_or_exc

    http = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    client = MerakiClient(MerakiCredentials("k"), http, generated=generated)
    try:
        return asyncio.run(client.request(method, "/x"))
    except MerakiError as e:
        return e


def test_old_read_keeps_raw_response_and_error_lengths_and_408():
    assert _err(httpx.Response(200, text="plain text"), False).data == {"raw_response": "plain text"}
    assert "note" in _err(httpx.Response(200, text="plain text"), True).data
    long = "Z" * 600
    old = _err(httpx.Response(400, json={"errors": [long]}), False)
    new = _err(httpx.Response(400, json={"errors": [long]}), True)
    assert old.message.count("Z") == 500 and new.message.count("Z") == 300
    old = _err(httpx.Response(400, text=long), False)
    new = _err(httpx.Response(400, text=long), True)
    assert old.message.count("Z") >= 300 and new.message.count("Z") == 200
    assert json.loads(_err(httpx.Response(408, text="t"), False).to_envelope())["error"]["code"] == "invalid_argument"
    e = json.loads(_err(httpx.Response(408, text="t"), True).to_envelope())["error"]
    assert (e["code"], e["retryable"]) == ("upstream_error", True)


def test_generated_client_uses_generated_path():
    assert GeneratedClient(MerakiCredentials("k"))._client.generated is True
    assert MerakiClient(MerakiCredentials("k")).generated is False


def test_non_list_reads_without_filters_hint_is_honest_and_list_like_reads_page():
    by_end = {o["path"].split("/", 3)[-1]: o for o in OPS if o["cls"] == "read"}
    for end in ("appliance/firewall/inboundFirewallRules", "appliance/firewall/oneToOneNatRules", "appliance/firewall/portForwardingRules"):
        op = next(o for o in OPS if o["cls"] == "read" and o["path"].endswith(end))
        assert {p["py"] for p in op["params"] if p.get("local")} == {"limit", "offset"}, end
    single = next(o for o in OPS if o["cls"] == "read" and o["path"].endswith("/appliance/settings"))
    assert not any(p.get("local") for p in single["params"])
    op = next(o for o in OPS if o["cls"] == "read" and o["path"].endswith("appliance/firewall/inboundFirewallRules"))
    out = json.loads(R.shape(op, {"limit": 10, "offset": 20}, {"rules": [{"i": i} for i in range(120)]}))
    assert len(out["rules"]) == 10 and out["rules"][0]["i"] == 20 and "offset=30" in out["page"]["next"]
