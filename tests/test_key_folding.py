"""Withheld keys are matched after folding every non-alphanumeric to '_'; plurals of withheld singulars are withheld too."""
import json

import pytest

from meraki_mcp.tools import generated_rows as R

OP = {"params": []}
DOTTED = ["pass.word", "api.key", "license.key", "pre.shared.key", "remote.login.url", "custom.fields", "hourly.rate", "order.number",
          "pass/word", "api:key", "Pass.Word"]
PLURALS = ["remoteLoginLinks", "shareLinks", "links", "uris", "pins", "simPins", "scripts", "traces", "urls", "puks"]
KEPT = ["uplink", "downlink", "uplinks", "downlinks", "ping", "pings", "shipping", "linkSpeed", "name", "messages", "descriptions", "contents", "cost_centre"]


def _shape(data):
    return json.loads(R.shape(OP, {}, data))


@pytest.mark.parametrize("key", DOTTED + PLURALS)
def test_withheld_at_any_depth(key):
    out = json.dumps(_shape({"a": "x", key: "ZZLEAK", "rows": [{"n": 1, key: "ZZLEAK", "in": {key: "ZZLEAK"}}]}))
    assert "ZZLEAK" not in out and "\"a\": \"x\"" in out
    assert "ZZLEAK" not in json.dumps(_shape([{"n": 1, key: "ZZLEAK"}] * 3))


@pytest.mark.parametrize("key", KEPT)
def test_legit_keys_stay(key):
    assert _shape({key: "VISIBLE"})[key] == "VISIBLE"


@pytest.mark.parametrize("label", ["pass.word", "api.key", "pre.shared.key", "license.key", "Pass.Word"])
@pytest.mark.parametrize("name_key", ["name", "label", "key", "field.name"])
def test_pair_names_with_dots(label, name_key):
    out = json.dumps(_shape([{name_key: label, "value": "ZZLEAK", "other": "ZZLEAK2"}]))
    assert "ZZLEAK" not in out


def test_ospf_cost_only_renames_bare_cost():
    data = {"ospf": {"cost": 10, "unit.cost": 5, "license_cost": 6, "hourly.rate": 7, "ospf_unit_cost": 8, "ospfLicenseCost": 9,
                     "areas": [{"cost": 3, "total_cost": 4}]}}
    out = R.shape({"params": [], "name": "x", "path": "/ospf"}, {}, data)
    got = json.loads(out)["ospf"]
    assert got["ospf_cost"] == 10
    assert set(got) == {"ospf_cost", "areas"}
    assert "unit" not in out and "license" not in out and "total" not in out
    assert got["areas"] == [{"ospf_cost": 3}]


def test_cost_outside_ospf_dropped():
    assert _shape({"cost": 5, "ospf_unit_cost": 6, "x": 1}) == {"x": 1}
