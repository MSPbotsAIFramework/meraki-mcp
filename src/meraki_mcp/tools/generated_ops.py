"""Generated from the vendor OpenAPI spec by t725 gen_tools.py (split by resource). Do not edit by hand."""
SPEC_VERSION = '1.77.0'
import re
from meraki_mcp.tools.generated_ops_administered_other import OPS as _administered_other
from meraki_mcp.tools.generated_ops_devices_livetools import OPS as _devices_livetools
from meraki_mcp.tools.generated_ops_devices_other import OPS as _devices_other
from meraki_mcp.tools.generated_ops_extra import OPS as _extra
from meraki_mcp.tools.generated_ops_networks_appliance import OPS as _networks_appliance
from meraki_mcp.tools.generated_ops_networks_other import OPS as _networks_other
from meraki_mcp.tools.generated_ops_networks_sm import OPS as _networks_sm
from meraki_mcp.tools.generated_ops_networks_switch import OPS as _networks_switch
from meraki_mcp.tools.generated_ops_networks_wireless import OPS as _networks_wireless
from meraki_mcp.tools.generated_ops_organizations_appliance import OPS as _organizations_appliance
from meraki_mcp.tools.generated_ops_organizations_assurance import OPS as _organizations_assurance
from meraki_mcp.tools.generated_ops_organizations_devices import OPS as _organizations_devices
from meraki_mcp.tools.generated_ops_organizations_other import OPS as _organizations_other
from meraki_mcp.tools.generated_ops_organizations_policies import OPS as _organizations_policies
from meraki_mcp.tools.generated_ops_organizations_wireless import OPS as _organizations_wireless
OPS = [
    *_administered_other,
    *_devices_livetools,
    *_devices_other,
    *_extra,
    *_networks_appliance,
    *_networks_other,
    *_networks_sm,
    *_networks_switch,
    *_networks_wireless,
    *_organizations_appliance,
    *_organizations_assurance,
    *_organizations_devices,
    *_organizations_other,
    *_organizations_policies,
    *_organizations_wireless,
]

# Operations whose answer carries a secret in plain text (returned unfiltered).
SECRET_TOOLS = frozenset({
    'meraki_generate_administered_identities_me_api_keys_53d0d6',
    'meraki_create_device_appliance_vmx_authentication_token_7024e0',
    'meraki_get_network_wireless_ssid_identity_psks_cda524',
    'meraki_create_network_wireless_ssid_identity_psk_3aaed0',
    'meraki_get_network_wireless_ssid_identity_psk_cab6ed',
    'meraki_update_network_wireless_ssid_identity_psk_35a143',
    'meraki_get_organization_sm_vpp_accounts_3538e0',
    'meraki_get_organization_sm_vpp_account_e13e18',
})

# Response keys (lower-cased) that are never returned: secrets, free-form text, links, personal contact data, rates.
# Matched against the lower-cased key, so camelCase names read as one word ("sharedsecret", "uplinkselection").
DROP_PATTERN = (
    r"^(?:"
    # secrets: passwords, PSKs, shared secrets, SNMP community / v3 passwords, tokens, keys, certificates, SIM pin
    r".*(pass(word|wd|phrase|code)|(auth|priv)pass$|psk|secret|token|credential|communit(y|ies)|certificate|bearer)"
    r"|^(.*_)?keys?$|.*(api|auth|license|licence|private|public|shared|ssh|encryption|master|access|activation|webhook|radius|snmp|wep)_?keys?$"
    r"|.*authentication_?keys?$"
    r"|^(pins?|puks?)$"
    # free-form text: notes, comments, bodies, command output, scripts, logs
    r"|^(notes?|comments?|body|output|stdout|stderr|commands?|scripts?|traces?|logs?|payload|content|rawoutput)$"
    # links and uris (not uplink / downlink)
    r"|.*urls?$|.*(?<!up)(?<!down)links?$|^uris?$|.*href"
    # personal contact data
    r"|.*(email|phone|username)|^login$|^msisdn$|^(first|last|full)_?name$"
    # money: prices and per-unit costs (an OSPF "cost" is a routing metric and stays)
    r"|.*(price|pricing)|.*(unit|total|monthly|annual)_?cost|.*cost_?(per|rate|amount)"
    # round 2: keys are only lower-cased ("simpin", "redirecturi", "ospfmd5key"), never split at the capitals
    # secrets: pins, private / signing / vpn / tunnel / tacacs keys, bare passwords, tokens, certs
    r"|^(?:.*(?:sim|cellular|scep|puk)_?)?pins?(?:_?codes?)?$|.*pincodes?"
    r"|.*priv(?:ate)?_?key|.*md5_?key|.*tacac[sk]?_?key|.*tacack|.*(?:signing|security|vpn|tunnel)_?keys?"
    r"|^(?:pwd|pw|pass|passkey)$|.*_(?:pwd|pw)$|.*(?<!by)(?<!com)pass$|.*pwd$"
    r"|.*jwt|.*cookie|.*authorization|.*session_?ids?$|.*signature|.*hmac"
    r"|^(?:.*_)?t?otp(?:_?code)?$"
    r"|.*cert$|.*certs$|.*pem$|.*cacert|.*csr$|.*keystore"
    # links and endpoints
    r"|.*uris?$|.*url_?path|^endpoints?$|.*webhook|.*website|.*qr_?code"
    # personal data: phone, user, identity, names
    r"|^(?:tel|telephone|mobile|mobilephone|fax|user|users|identity|upn|userprincipalname)$"
    r"|.*(?:sam_?account_?name|loginname|login_name|displayname|display_name|givenname|given_name|surname)"
    # free-form text and per-client names
    r"|^(?:description|details|message|remarks?|memo|summary|text|info|alert_?data|fixed_?ip_?assignments|raw_?response)$"
    r"|.*(?:command|cli|script)_?output"
    # money: license cost, hourly rate, amounts, fees, list prices (exchange / tax / currency rates and OSPF cost stay)
    r"|.*(?:license|licence|hardware|service|hourly)_?cost|.*(?:hourly|billing)_?rate|^rate$|^amount$|^fee$|.*msrp"
    # orders and per-device physical location
    r"|^order_?numbers?$|^(?:address|lat|lng)$"
    # round 3: automation / request payloads, connection strings, money (budget, margin, revenue, rates of charge, bare cost),
    # custom fields, published ids, report access, external links. A bare "cost" is dropped everywhere except in OSPF
    # data, where generated_rows renames it to ospf_cost before this pattern is applied.
    r"|.*automation[\s_-]?params?|.*uri[\s_-]?params?|.*request[\s_-]?bod(?:y|ies)|.*connection[\s_-]?strings?"
    r"|.*budgets?|.*margins?|.*revenues?|^costs?$|^(?!ospf_?costs?$).*cost$"
    r"|^rates$|^(?!.*(?:tax|exchange|currency|fx))(?:.*[\s_-])?(?:hourly|billing|charge|labou?r|bill|cost|price|service|license|licence)[\s_-]?rates$"
    r"|.*custom[\s_-]?fields?"
    r"|.*published[\s_-]?ids?|.*report[\s_-]?access|.*external[\s_-]?links?"
    r")"
)
# Every generated read is marked as not yet tested with a live account.
UNTESTED = True

# Parameters that would confirm withheld data by matching it: order numbers (dropped from the output) and the free-text
# search of intrusion rules, which matches the description (dropped from the output).
_NO_ORDER_FILTER = "/inventory/devices"
_NO_SEARCH = ("/appliance/security/intrusion/policies", "/appliance/security/intrusion/ruleGroups", "/appliance/security/intrusion/rules")
for _op in OPS:
    if _op["cls"] != "read":
        continue
    _op["params"] = [
        p for p in _op["params"]
        if not (p["py"] == "search" and any(x in _op["path"] for x in _NO_SEARCH))
        and not (p["wire"].startswith("orderNumbers") and _op["path"].endswith(_NO_ORDER_FILTER))
    ]

# Lists the upstream API cannot page get local limit / offset (never sent on the wire, see generated_rows.shape):
# those whose summary opens as a list, and those whose summary or path names plural things (rules, ports, statuses,
# a "by..." breakdown, a top-N). Single records and settings objects get none.
_LIST = re.compile(r"^(List|Lists|Fetch the .*(profiles|records|assignments)|Return a list|Get a list)\b", re.IGNORECASE)
_PLURAL = re.compile(
    r"\b(rules|destinations|categories|options|subnets|prefixes|statuses|stages|lists|ports|for every|grouped by|top \d+)\b", re.IGNORECASE
)
_BREAKDOWN = re.compile(r"/by[A-Z][A-Za-z]*$|/summary/top/")


def _lists_rows(op: dict) -> bool:
    summary = (op["summary"] or "").split(". ")[0]
    if _LIST.match(summary):
        return True
    if op["path"].endswith("/overview"):  # one summary object
        return False
    return bool(_PLURAL.search(summary) or _BREAKDOWN.search(op["path"])) and not re.search(r"\b(a|single|one) (switch )?port\b", summary, re.IGNORECASE)


for _op in OPS:
    if _op["cls"] == "read" and not any(p["wire"] == "perPage" for p in _op["params"]) and _lists_rows(_op):
        _op["params"] += [
            {"py": "limit", "wire": "limit", "loc": "query", "req": False, "type": "integer", "item": None, "enum": None, "csv": False,
             "local": True, "desc": "Rows to return (1-50, default 50). Applied here, not by Meraki."},
            {"py": "offset", "wire": "offset", "loc": "query", "req": False, "type": "integer", "item": None, "enum": None, "csv": False,
             "local": True, "desc": "Rows to skip, to read the next page. Applied here, not by Meraki."},
        ]

# Review results: class corrections, what each change does and whether it can be undone, tools that return a secret.
from meraki_mcp.tools.generated_effects import EFFECTS, RECLASS, SECRET_NAMES  # noqa: E402

DROP_PATTERN = DROP_PATTERN[:-1] + (r"|.*recipients?|.*weborderid|.*login_?identifier|.*event_?details|.*sms_?numbers?|^last_?user$|.*user_?supplied_?address"
                                    r"|^(?:latitude|longitude)$|.*(?:contact|owner)_?name$|.*(?:claim|product|pairing|enrollment|registration|activation|access|security)_?(?:key|code)s?$)")
SECRET_TOOLS = frozenset(SECRET_TOOLS) | frozenset(SECRET_NAMES)
_PREFIX = "Returns a password / secret in plain text: "
for _op in OPS:
    if _op["name"] in RECLASS:
        _op["cls"] = RECLASS[_op["name"]]
    if _op["name"] in SECRET_TOOLS and (_op["summary"] or "").startswith(_PREFIX):  # generated.py adds the note itself
        _op["summary"] = _op["summary"][len(_PREFIX):]
EFFECTS = {**EFFECTS, **{
    "meraki_generate_administered_identities_me_api_keys_53d0d6": "Changes: creates a new API key for the calling user; the key is shown only in this answer. Undo: revoke the key in the dashboard.",
    "meraki_create_device_appliance_vmx_authentication_token_7024e0": "Changes: issues a new vMX authentication token (valid for a limited time). Undo: not needed, it expires; it cannot be revoked here.",
    "meraki_create_network_wireless_ssid_identity_psk_3aaed0": "Changes: adds an identity PSK to the SSID. Undo: delete it in the dashboard.",
    "meraki_update_network_wireless_ssid_identity_psk_35a143": "Changes: overwrites the given fields of an identity PSK (name, passphrase, group policy, expiry). Undo: send the old values again; an old passphrase cannot be read back once replaced.",
}}

# Query filters that match a value the answer withholds would confirm a guessed value (emails, usernames, notes, urls...).
_DROP_RE = re.compile(DROP_PATTERN, re.IGNORECASE)
REMOVED_FILTERS = []
for _op in OPS:
    if _op["name"] in SECRET_TOOLS:
        continue
    _keep = []
    for _p in _op["params"]:
        _k = re.sub(r"[^a-z0-9_]", "", _p["wire"].lower())
        if _p["loc"] == "query" and not _p.get("local") and _op["method"] == "GET" and _op["cls"] in ("read", "restricted_read") and not _k.endswith("ids") and _DROP_RE.search(_k):
            REMOVED_FILTERS.append((_op["name"], _p["wire"]))
        else:
            _keep.append(_p)
    _op["params"] = _keep

for _op in OPS:  # the spec description often starts with the summary again
    _s = _op["summary"] or ""
    _first = _s.split(". ")[0]
    if _first and _s.count(_first + ". ") > 1 or _s.startswith(_first + ". " + _first):
        _op["summary"] = _s.replace(_first + ". ", "", 1) if _s.startswith(_first + ". " + _first) else _s
EFFECTS.update({
    "meraki_clip_device_camera_33bc9f": "Changes: creates a video clip export job on the camera. Undo: not needed; the clip expires.",
    "meraki_validate_administered_licensing_subscription_subs_821c9a": "Changes: nothing is claimed; the claim key is only checked (validate). Undo: not needed.",
    "meraki_preview_organization_inventory_orders_4b7b14": "Changes: nothing; previews an order claim. Undo: not needed.",
})
