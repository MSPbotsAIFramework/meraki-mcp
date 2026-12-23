"""Withheld keys are matched after normalising hyphens, spaces and case; name/value pairs hide their siblings (T-725 round 3)."""
import asyncio
import json

import httpx
import pytest

from meraki_mcp import api_client as api
from meraki_mcp.api_client import MerakiClient, MerakiCredentials
from meraki_mcp.tools import generated_rows as R

LEAKY = ["Pass-Word", "api-key", "pin-code", "private-key", "md5-key", "ssh-key", "pass word", "Pass_Word", "sim-pin", "user-name",
         "e-mail", "hourly-rate", "license-cost", "order-number", "passWord", "API Key"]
KEPT = ["cost_centre", "cost-centre", "exchange_rate", "exchange-rate", "tax_rate", "tax rate", "currency", "name", "serial"]
OP = {"params": []}


def _shape(data):
    return json.loads(R.shape(OP, {}, data))


def _rows(out):
    return out["items"] if isinstance(out, dict) else out


@pytest.mark.parametrize("key", LEAKY)
def test_variant_keys_removed_top_level_and_nested(key):
    out = _shape({"a": "x", key: "ZZLEAK", "rows": [{"n": 1, key: "ZZLEAK", "inner": {key: "ZZLEAK"}}]})
    assert "ZZLEAK" not in json.dumps(out)
    assert out["a"] == "x"
    paged = _shape([{"n": 1, key: "ZZLEAK"}] * 3)
    assert "ZZLEAK" not in json.dumps(paged)


def test_variant_keys_removed_in_long_lists():
    rows = [{"n": i, "Pass-Word": "ZZLEAK", "x": "y" * 400} for i in range(120)]
    assert "ZZLEAK" not in R.shape(OP, {}, rows)


@pytest.mark.parametrize("key", KEPT)
def test_keep_list(key):
    assert _shape({key: "VISIBLE"})[key] == "VISIBLE"


@pytest.mark.parametrize("name_key", ["name", "label", "field", "header", "column", "option", "variable", "prop", "path", "kind", "tag",
                                      "key", "setting", "title", "parameter", "attribute", "property", "id"])
@pytest.mark.parametrize("text", ["Password", "passw0rd", "Login Pin", "api-key", "SNMP community", "Pass Word"])
def test_pair_hides_every_other_scalar(name_key, text):
    row = {name_key: text, "payload_text": "SECRET1", "v": "SECRET2", "amount_x": 5, "other": True, "setting_id": 7}
    out = _shape([row])
    dumped = json.dumps(out)
    assert "SECRET" not in dumped and "true" not in dumped
    assert _rows(out)[0]["setting_id"] == 7


def test_pair_with_ordinary_name_is_kept():
    out = _shape([{"name": "Hostname", "v": "VISIBLE"}])
    assert _rows(out)[0]["v"] == "VISIBLE"


def _client(status, body, method="DELETE"):
    http = httpx.AsyncClient(transport=httpx.MockTransport(lambda r: httpx.Response(status, content=body)))
    return MerakiClient(MerakiCredentials("k"), http)


@pytest.mark.parametrize("status,body", [(200, b""), (200, b"<html>ok</html>")])
def test_delete_unclear_200_may_have_executed(status, body):
    c = _client(status, body)
    with pytest.raises(api.MerakiError) as e:
        asyncio.run(c.delete("/x"))
    env = json.loads(e.value.to_envelope())
    assert "check" in json.dumps(env).lower()
    assert env["error"]["retryable"] is False if "error" in env else env.get("retryable") is False


def test_delete_204_is_success():
    assert asyncio.run(_client(204, b"").delete("/x")) is None
