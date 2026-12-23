# Copyright 2026 MSPbots.ai
# SPDX-License-Identifier: Apache-2.0
"""How a long list answer is cut so that the caller can go on.

Lists Meraki pages (``perPage``) are cut to what fits one answer and told how to get the next page. Lists without an
upstream page parameter carry local ``limit``/``offset`` params (never sent on the wire) and are sliced here.
Answers that fit are left to the default rendering.
"""
import json
import re
from typing import Any

from . import generated as g

MAX_ROWS = g.MAX_ITEMS
BUDGET = g.MAX_CHARS - 1000  # room for the paging note


PAGE_CAP = 50
_RANGE = re.compile(r"(Acceptable range is )(\d+)( ?- ?)(\d+)")
_NAME_KEYS = frozenset((
    "name", "label", "field", "fieldname", "field_name", "header", "column", "option", "variable", "prop", "path", "kind", "tag",
    "key", "setting", "title", "parameter", "attribute", "property", "id",
))
_VALUE_KEYS = frozenset(("value", "values", "display", "data", "val", "text", "old_value", "new_value", "oldvalue", "newvalue", "current_value", "currentvalue"))
# Any key that reads as the name half of a name/value pair, and any key that reads as the value half.
_NAME_SUFFIX = re.compile(r"(?:name|key|label|title|field|setting|property|param|attribute|identifier|item|entry|metric|type)s?$")
_VALUE_SUFFIX = re.compile(r"(?:value|val|data|text|content|string|default)s?$")
_CAMEL = re.compile(r"(?<=[a-z0-9])(?=[A-Z])")
_INTERNAL = ("per_page", "starting_after", "ending_before", "limit", "offset", "total_pages")
_LEET = str.maketrans("013457@$", "oieastas")
_SECRET_WORD = re.compile(
    r"^(?:pass(?:word|wd|phrase|code)?|pwd|pin|puk|secret|token|psk|credentials?|communit(?:y|ies)|certificate|bearer|otp|login|username|email|phone)s?$"
)


def _norm(key: Any) -> tuple[str, str]:
    """A key as snake_case and squashed: 'Pass-Word', 'pass word', 'pass.word', 'Pass_Word' all read as password."""
    text = re.sub(r"[^a-z0-9]+", "_", str(key).strip().lower()).strip("_")
    return text, text.replace("_", "")


def _held(key: Any) -> bool:
    """True when a key (any case, hyphens, spaces, underscores) names withheld data."""
    snake, squashed = _norm(key)
    return bool(g.DROP_PATTERN.search(snake) or g.DROP_PATTERN.search(squashed))


def _name_forms(text: str) -> set[str]:
    """The ways one label can be written: 'API Key', 'api-key', 'apiKey', 'pass word', 'passw0rd' all name the same kind of thing."""
    text = text.strip()
    out = set()
    for t in (text, text.translate(_LEET)):
        snake = re.sub(r"[^A-Za-z0-9]+", "_", t).strip("_")
        out |= {t, snake, snake.replace("_", ""), _CAMEL.sub("_", snake)}
    return {f.lower() for f in out if f}


def _names_secret(label: str) -> bool:
    forms = _name_forms(label)
    if any(g.DROP_PATTERN.search(f) for f in forms):
        return True
    return any(_SECRET_WORD.match(w) for f in forms for w in re.split(r"[^a-z0-9]+", f) if w)


def _is_name_key(k: Any) -> bool:
    snake, squashed = _norm(k)
    return snake in _NAME_KEYS or snake == "k" or bool(_NAME_SUFFIX.search(squashed))


def _is_value_key(k: Any) -> bool:
    snake, squashed = _norm(k)
    return snake in _VALUE_KEYS or bool(_VALUE_SUFFIX.search(squashed))


def _idlike(k: Any, v: Any) -> bool:
    return isinstance(v, int) and not isinstance(v, bool) and re.search(r"(^|_)id$|id$", str(k).lower()) is not None


def _prepare(o: Any, ospf: bool = False) -> Any:
    """Remove withheld keys (normalised) and, in a name/value pair whose name is withheld, every other field (vendor side of slim).

    A bare ``cost`` is withheld (money) except inside OSPF data, where it is a routing metric and is returned as ``ospf_cost``.
    """
    if isinstance(o, list):
        return [_prepare(v, ospf) for v in o]
    if not isinstance(o, dict):
        return o
    names = [k for k, v in o.items() if _is_name_key(k) and (_norm(k)[0] in _NAME_KEYS or not _norm(k)[1].endswith(("key", "keys")) or not _held(k)) and isinstance(v, str) and _names_secret(v)]
    out = {}
    for k, v in o.items():
        child_ospf = ospf or "ospf" in _norm(k)[1]
        if ospf and _norm(k)[1] in ("cost", "costs") and not isinstance(v, (dict, list)):
            out["ospf_cost" if _norm(k)[1] == "cost" else "ospf_costs"] = v
            continue
        if _held(k):
            continue
        if names and k not in names and not _idlike(k, v) and (not isinstance(v, (dict, list)) or _is_value_key(k)):
            continue
        out[k] = _prepare(v, child_ospf)
    return out


def _has_cut(o: Any) -> bool:
    if isinstance(o, dict):
        return "_truncated" in o or any(_has_cut(v) for v in o.values())
    if isinstance(o, list):
        return any(_has_cut(v) for v in o)
    return False


def _filters(op: dict[str, Any]) -> list[str]:
    """The names of the query parameters this operation really has, other than paging."""
    return [p["py"] for p in op["params"] if p["loc"] == "query" and not p.get("local") and p["py"] not in _INTERNAL]


def _narrow(op: dict[str, Any]) -> str:
    names = _filters(op)
    text = ("Narrow it with the filters this tool has (" + ", ".join(names[:8]) + ")") if names else (
        "This tool has no filters to narrow it; use a more specific tool or the id of one record")
    if any(p["wire"] == "perPage" for p in op["params"]):
        text += ", or lower per_page"
    return text + "."


def _fit(rows: list[Any]) -> tuple[list[Any], bool]:
    """The first rows that fit in one answer (at least one), and whether one had to be replaced by a short form."""
    out: list[Any] = []
    size = 0
    short = False
    for row in rows:
        row = g.slim(row, 1)
        if row is None:
            row = {}
        length = len(json.dumps(row, ensure_ascii=False, separators=(",", ":"))) + 1
        if not out and length > BUDGET:  # one row alone is too long: keep a short form so that paging goes on
            row = {"_too_long": "This row is too long to show."}
            length = 40
            short = True
        if size + length > BUDGET:
            break
        size += length
        out.append(row)
    return out, short


def _int(v: Any, default: int) -> int:
    return v if isinstance(v, int) and not isinstance(v, bool) else default


def _dump(o: Any) -> str:
    return json.dumps(o, ensure_ascii=False, separators=(",", ":"))


def _render(op: dict[str, Any], data: Any) -> str:
    """Default rendering of an answer that needs no paging note, plus a way on where something was cut."""
    slimmed = g.slim(data)
    text = _dump(slimmed)
    if len(text) > g.MAX_CHARS:
        return json.dumps({"truncated": True, "partial": text[: g.MAX_CHARS - 1000], "hint": "The answer is too long and was cut. " + _narrow(op)}, ensure_ascii=False)
    if _has_cut(slimmed):
        hint = "Some lists inside the answer were cut at 50 items. " + _narrow(op)
        if isinstance(slimmed, dict):
            return _dump({**slimmed, "_hint": hint})
        return _dump({"items": slimmed, "page": {"hint": hint}})
    return text


async def guard(op: dict[str, Any], kw: dict[str, Any], client: Any) -> str | None:
    """Refuses out-of-range paging before any request goes out (nothing is clamped)."""
    body = kw.get("body")
    if "/liveTools/" in op["path"] and isinstance(body, dict) and any(str(k).lower() == "callback" for k in body):
        return g.error_envelope("invalid_argument", "A callback is not accepted: the job result would bypass the response filtering. Poll the job instead.")
    for p in op["params"]:
        v = kw.get(p["py"])
        if v is None:
            continue
        if p["wire"] == "perPage" and p["type"] == "integer":
            lo, hi = _page_range(p)
            if isinstance(v, bool) or not isinstance(v, int) or not lo <= v <= hi:
                return g.error_envelope("invalid_argument", f"{p['py']} must be a whole number from {lo} to {hi}.")
        elif p.get("local") and p["py"] == "limit":
            if isinstance(v, bool) or not isinstance(v, int) or not 1 <= v <= PAGE_CAP:
                return g.error_envelope("invalid_argument", f"limit must be a whole number from 1 to {PAGE_CAP}.")
        elif p.get("local") and p["py"] == "offset":
            if isinstance(v, bool) or not isinstance(v, int) or v < 0:
                return g.error_envelope("invalid_argument", "offset must be a whole number of 0 or more.")
    return None


def _per_page_min(op: dict[str, Any]) -> int:
    return next((_page_range(p)[0] for p in op["params"] if p["wire"] == "perPage"), 1)


def _page_range(p: dict[str, Any]) -> tuple[int, int]:
    m = _RANGE.search(p.get("desc") or "")
    lo, hi = (int(m.group(2)), int(m.group(4))) if m else (1, PAGE_CAP)
    return lo, min(hi, PAGE_CAP)


def apply_limits() -> None:
    """Advertise the cap of 50 in the parameter text (once; the guard enforces it)."""
    for op in g.OPS:
        for p in op["params"]:
            if p["wire"] != "perPage" or p["type"] != "integer" or p.get("_capped"):
                continue
            lo, hi = _page_range(p)
            desc = p.get("desc") or ""
            if _RANGE.search(desc):
                desc = _RANGE.sub(lambda m: f"{m.group(1)}{lo} - {hi}", desc)
            else:
                desc = f"{desc} Acceptable range is {lo} - {hi}.".strip()
            p["desc"] = re.sub(r"Default is (\d+)", lambda m: f"Default is {min(int(m.group(1)), PAGE_CAP)}", desc) + f" At most {PAGE_CAP} rows per page are shown; larger values are refused."
            p["_capped"] = True


apply_limits()


def set_schema_limits(mcp: Any) -> None:
    """Put minimum/maximum of the paging params into the tool schemas (best effort; the guard enforces them)."""
    try:
        tools = mcp._tool_manager._tools
    except AttributeError:
        return
    for op in g.OPS:
        tool = tools.get(op["name"])
        props = (getattr(tool, "parameters", None) or {}).get("properties") if tool else None
        if not props:
            continue
        for p in op["params"]:
            spec = props.get(p["py"])
            if not isinstance(spec, dict):
                continue
            if p["wire"] == "perPage":
                lo, hi = _page_range(p)
            elif p.get("local") and p["py"] == "limit":
                lo, hi = 1, PAGE_CAP
            elif p.get("local") and p["py"] == "offset":
                spec["minimum"] = 0
                continue
            else:
                continue
            for target in (spec, *spec.get("anyOf", [])):
                if isinstance(target, dict) and target.get("type") == "integer":
                    target["minimum"], target["maximum"] = lo, hi


def shape(op: dict[str, Any], kw: dict[str, Any], data: Any) -> str | None:
    """The answer for a long list with the way to the next page."""
    if op.get("name") in g.SECRET_TOOLS:  # a secret answer is returned whole by the common renderer
        return None
    data = _prepare(data, "ospf" in (op.get("name", "") + op.get("path", "")).lower())
    local = any(p["py"] == "offset" and p.get("local") for p in op["params"])
    paged = any(p["wire"] == "perPage" for p in op["params"])
    cursor = None
    other: dict[str, Any] = {}
    if isinstance(data, dict) and isinstance(data.get("items"), list) and "next_cursor" in data:  # GeneratedClient: Link rel=next
        rows, cursor, key = data["items"], data["next_cursor"], "items"
    elif isinstance(data, list):
        rows, key = data, "items"
    elif isinstance(data, dict):
        lists = [k for k, v in data.items() if isinstance(v, list) and not _held(k)]
        if not lists:
            return _render(op, data)
        key = max(lists, key=lambda k: len(data[k]))
        rows = data[key]
        rest = {k: v for k, v in data.items() if k != key and not _held(k)}
        other = g.slim(rest, 1) or {}
    else:
        return _render(op, data)
    if local:
        limit = _int(kw.get("limit"), MAX_ROWS)
        limit = min(max(limit, 1), MAX_ROWS)  # the guard has refused anything else
        start = max(_int(kw.get("offset"), 0), 0)
        kept, short = _fit(rows[start : start + limit])
        page: dict[str, Any] = {"returned": len(kept), "total": len(rows)}
        if start + len(kept) < len(rows):
            page["next"] = f"Call again with offset={start + len(kept)}."
    else:
        kept, short = _fit(rows[:MAX_ROWS])
        if len(kept) == len(rows) and not short:
            return _render(op, data)  # fits: default rendering (it also carries next_cursor and its note)
        cursor = None  # the cursor lies after the whole upstream page, of which only part is shown
        page = {"returned": len(kept), "total_in_page": len(rows)}
        if paged:
            page["next"] = (
                f"Only {len(kept)} of {len(rows)} rows are shown. Call again with perPage={max(len(kept), _per_page_min(op))} (parameter per_page; same other "
                "parameters, and the same startingAfter if you gave one), then pass each next_cursor as startingAfter (parameter starting_after)."
            )
        else:
            page["next"] = f"Only {len(kept)} of {len(rows)} rows are shown and this endpoint has no paging. " + _narrow(op)
    if short:
        page["hint"] = "A row is too long to show. " + _narrow(op)
    elif _has_cut(kept):
        page["hint"] = "Some lists inside a row were cut at 50 items. " + _narrow(op)
    if cursor and "next" not in page:
        page["next"] = "More rows exist. Pass next_cursor as startingAfter (parameter starting_after; same other parameters) for the next page."
    body: dict[str, Any] = {key: kept, **other}
    if cursor:
        body["next_cursor"] = cursor
    body["page"] = page
    return _dump(body)
