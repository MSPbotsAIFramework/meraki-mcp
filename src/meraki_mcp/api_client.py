# Copyright 2026 MSPbots.ai
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#     http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.
"""Async client for the Cisco Meraki Dashboard API (v1)."""

import asyncio
import logging
import re
import time
from dataclasses import dataclass
from http.cookiejar import CookieJar, DefaultCookiePolicy
from typing import Any
from urllib.parse import parse_qs, urlparse

import httpx

from ._json import error_envelope
from .config import MERAKI_HOST, api_base_url

logger = logging.getLogger("meraki_mcp.api")
logging.getLogger("httpx").setLevel(logging.WARNING)  # its request lines carry the full url

_TIMEOUT = httpx.Timeout(connect=5.0, read=30.0, write=10.0, pool=5.0)
_MAX_RETRIES = 3
_MAX_BACKOFF_SECONDS = 20.0
# Whole-call budget including retries; the gateway times a tool call out at 120s.
_CALL_BUDGET_SECONDS = 100.0

# One connection pool for the process. It never holds credentials: the
# Authorization header is set per request from the caller's own key. Meraki
# redirects to the organization's shard host; httpx drops the Authorization
# header on cross-host redirects, so redirects are followed by hand below.
_shared_http_client: httpx.AsyncClient | None = None


class _RejectAllCookies(DefaultCookiePolicy):
    """Never store or send a cookie: the HTTP client is shared by every tenant."""

    def set_ok(self, cookie, request) -> bool:  # noqa: ANN001 - stdlib signature
        return False

    def return_ok(self, cookie, request) -> bool:  # noqa: ANN001 - stdlib signature
        return False


def _no_cookies() -> CookieJar:
    # A plain CookieJar: httpx uses it as is (an httpx.Cookies would be copied into a default jar).
    return CookieJar(policy=_RejectAllCookies())


def _get_shared_http_client() -> httpx.AsyncClient:
    global _shared_http_client
    if _shared_http_client is None:
        _shared_http_client = httpx.AsyncClient(cookies=_no_cookies(), timeout=_TIMEOUT, follow_redirects=False)
    return _shared_http_client


# status_code -> (error code, retryable). 0 means no HTTP response at all
# (connection error or timeout).
_STATUS_TO_CODE: dict[int, tuple[str, bool]] = {
    0: ("upstream_error", True),
    400: ("invalid_argument", False),
    401: ("unauthorized", False),
    403: ("unauthorized", False),
    404: ("not_found", False),
    409: ("invalid_argument", False),
    422: ("invalid_argument", False),
    429: ("rate_limited", True),
}


def classify_status(status_code: int, generated: bool = False) -> tuple[str, bool]:
    """``generated`` marks the spec-generated tools (and failed changes): only they treat a 408 as an upstream error."""
    if status_code == 408 and generated:
        return "upstream_error", True
    if status_code in _STATUS_TO_CODE:
        return _STATUS_TO_CODE[status_code]
    if status_code >= 500:
        return "upstream_error", True
    if status_code >= 400:
        return "invalid_argument", False
    return "upstream_error", True


# A write that failed this way never reached the vendor; any other failure without an answer may have.
_NOT_SENT = (httpx.ConnectError, httpx.ConnectTimeout, httpx.PoolTimeout)


class MerakiError(Exception):
    """``write`` marks a failed change: it is never reported as retryable."""

    def __init__(self, status_code: int, message: str, *, write: bool = False, generated: bool = False):
        self.status_code = status_code
        self.generated = generated
        self.message = message
        self.write = write
        super().__init__(f"Meraki API error {status_code}: {message}")

    def to_envelope(self) -> str:
        code, retryable = classify_status(self.status_code, self.generated or self.write)
        if self.write and self.status_code == 429:  # refused before it ran: safe to send again
            return error_envelope(code, self.message, True)
        return error_envelope(code, self.message, retryable and not self.write)


def _write_error(status_code: int, *, sent: bool = True, detail: str = "", generated: bool = False) -> MerakiError:
    """The error for a change that got no clear answer. It is sent once and never again (T-862)."""
    if not sent:
        return MerakiError(0, "Could not connect to Meraki. The request was not sent.", write=True, generated=generated)
    what = f"Meraki answered HTTP {status_code}" if status_code else "Meraki did not answer"
    if detail:
        what += f" ({detail[:300]})"
    return MerakiError(
        status_code,
        f"Result unknown: {what}. The change may already have been carried out. "
        "Check in Meraki first; do not run it again before that.",
        write=True,
        generated=generated,
    )


@dataclass(frozen=True)
class MerakiCredentials:
    api_key: str
    org_id: str | None = None

    def __repr__(self) -> str:  # never leak the key into logs or tracebacks
        return f"MerakiCredentials(org_id={self.org_id!r}, api_key=<redacted>)"


@dataclass
class Page:
    data: Any
    next_cursor: str | None


class MerakiClient:
    """Thin wrapper over the Meraki Dashboard API for one caller's key."""

    def __init__(self, credentials: MerakiCredentials, http_client: httpx.AsyncClient | None = None, generated: bool = False):
        self.generated = generated  # True for the spec-generated tools; the old tools keep their original read behaviour
        self._credentials = credentials
        self._http = http_client
        self.org_id = credentials.org_id
        self.base_url = api_base_url()

    def _headers(self) -> dict[str, str]:
        return {"Authorization": f"Bearer {self._credentials.api_key}", "Accept": "application/json", "User-Agent": "MSPbotsMerakiMCP/1.0 MSPbots"}

    async def get(self, path: str, params: dict[str, Any] | None = None) -> Any:
        return (await self.request("GET", path, params=params)).data

    async def get_page(self, path: str, params: dict[str, Any] | None = None) -> Page:
        return await self.request("GET", path, params=params)

    async def put(self, path: str, body: Any = None) -> Any:
        return (await self.request("PUT", path, body=body)).data

    async def post(self, path: str, body: Any = None) -> Any:
        return (await self.request("POST", path, body=body)).data

    async def delete(self, path: str) -> Any:
        return (await self.request("DELETE", path)).data

    async def request(self, method: str, path: str, params: dict[str, Any] | None = None, body: Any = None, side_effect: bool = False, redact: tuple[str, ...] = ()) -> Page:
        http = self._http or _get_shared_http_client()
        url = f"{self.base_url}/{path.lstrip('/')}"
        path = _mask_path(path)  # the url keeps the real value; logs and messages see ***
        query = {k: _param_value(v) for k, v in (params or {}).items() if v is not None}
        gen = self.generated
        started = time.monotonic()
        attempt = 0
        redirects = 0
        while True:
            t0 = time.monotonic()
            resp: httpx.Response | None = None
            error: MerakiError | None = None
            exc: Exception | None = None
            try:
                kwargs: dict[str, Any] = {"params": query, "headers": self._headers()}
                if body is not None:
                    kwargs["json"] = body
                resp = await http.request(method, url, **kwargs)
                status = resp.status_code
            except httpx.TimeoutException as e:
                exc, status, error = e, 0, MerakiError(0, f"Timed out calling Meraki ({method} {path})", generated=gen)
            except httpx.RequestError as e:
                exc, status, error = e, 0, MerakiError(0, f"Network error calling Meraki ({method} {path}): {type(e).__name__}", generated=gen)

            logger.info("meraki_api method=%s path=%s status=%s ms=%d attempt=%d", method, path.split("?")[0], status, (time.monotonic() - t0) * 1000, attempt)

            # Follow shard redirects ourselves, only to Meraki hosts, keeping the key. The old tools follow them for changes too
            # (a redirect means nothing ran yet); the generated tools never redirect a change.
            if resp is not None and (not gen or (method == "GET" and not side_effect)) and status in (301, 302, 307, 308) and redirects < 3:
                target = resp.headers.get("location", "")
                host = urlparse(target).hostname or ""
                if not MERAKI_HOST.match(host):
                    raise MerakiError(502, f"Meraki redirected to an unexpected host for {path}", write=method != "GET", generated=gen)
                url, query, redirects = target, {}, redirects + 1
                continue

            # A change is sent once: after a timeout or a 5xx Meraki may already have done it.
            write = method != "GET" or side_effect
            retryable = not write and (status in (0, 429) or status >= 500)
            if retryable and attempt < _MAX_RETRIES:
                delay = _retry_delay(resp, attempt)
                if time.monotonic() - started + delay < _CALL_BUDGET_SECONDS:
                    attempt += 1
                    await asyncio.sleep(delay)
                    continue
            if error is not None:
                if write:
                    raise _write_error(0, sent=not isinstance(exc, _NOT_SENT), generated=gen) from exc
                raise error
            assert resp is not None
            # An unfollowed redirect is no confirmation either.
            if resp.status_code >= 400 or (write and resp.status_code >= 300):
                if write and (resp.status_code >= 500 or resp.status_code == 408 or resp.status_code < 400):
                    raise _write_error(resp.status_code, detail=_error_message(resp, path, gen, redact), generated=gen)
                if write and resp.status_code == 429:
                    raise MerakiError(429, "Not carried out: Meraki is rate limiting this key. Wait a little, then the same request can be sent again.", write=True, generated=gen)
                raise MerakiError(resp.status_code, _error_message(resp, path, gen, redact), write=write, generated=gen)
            data: Any = None
            has_body = bool(resp.content and resp.content.strip())
            if has_body:
                try:
                    data = resp.json()
                except ValueError:
                    if write:
                        raise _write_error(resp.status_code, detail="the answer was not JSON", generated=gen) from None
                    data = {"note": "Meraki answered with content that is not JSON; it is not shown."} if gen else {"raw_response": resp.text[:2000]}
            elif write and resp.status_code == 200:
                # Meraki answers a create or update with the record; an empty 200 confirms nothing (only a 204 does).
                raise _write_error(resp.status_code, detail="the answer was empty", generated=gen)
            return Page(data, _next_cursor(resp))


_SECRET_PATH = re.compile(r"(/api/keys/)(?!generate\b)[^/?]+")


def _mask_path(path: str) -> str:
    """Path segments that are themselves a secret (the tail of an API key) never reach logs or messages."""
    return _SECRET_PATH.sub(r"\1***", path)


def _param_value(value: Any) -> Any:
    if isinstance(value, bool):
        return "true" if value else "false"
    return value


def _next_cursor(resp: httpx.Response) -> str | None:
    """The startingAfter value of the Link header's rel=next URL, if any."""
    link = resp.headers.get("link", "")
    for part in link.split(","):
        if 'rel=next' in part.replace('"', ""):
            match = re.search(r"<([^>]+)>", part)
            if match:
                values = parse_qs(urlparse(match.group(1)).query).get("startingAfter")
                if values:
                    return values[0]
    return None


def _retry_delay(resp: httpx.Response | None, attempt: int) -> float:
    if resp is not None:
        retry_after = resp.headers.get("Retry-After")
        if retry_after:
            try:
                return max(0.0, min(float(retry_after), _MAX_BACKOFF_SECONDS))
            except ValueError:
                pass
    return min(float(2**attempt), _MAX_BACKOFF_SECONDS)


def _error_message(resp: httpx.Response, path: str, generated: bool = False, redact: tuple[str, ...] = ()) -> str:
    message = _raw_error_message(resp, path, generated)
    for secret in redact:  # the vendor may echo a secret that was sent
        message = message.replace(secret, "***")
    org = _ORG_PATH.match(path.split("?")[0])
    if resp.status_code == 404 and org:
        # Meraki answers 404, not 403, when an organization has API access disabled or the key cannot see it.
        message += (
            f". Organization {org.group(1)} may have API access disabled, or this API key has no access to it "
            "(Meraki answers 404 in both cases)."
        )
    return message


_ORG_PATH = re.compile(r"^/?organizations/([^/]+)")


def _raw_error_message(resp: httpx.Response, path: str, generated: bool = False) -> str:
    text_cap, list_cap = (200, 300) if generated else (300, 500)
    fallback = f"Meraki returned HTTP {resp.status_code} for {path.split('?')[0]}"
    try:
        payload = resp.json()
    except ValueError:
        text = resp.text.strip()
        if text.lower().startswith("<"):
            return fallback  # an HTML error page, not useful to the agent
        return f"{fallback}: {text[:text_cap]}" if text else fallback
    if isinstance(payload, dict):
        errors = payload.get("errors")
        if isinstance(errors, list) and errors:
            return f"{fallback}: {'; '.join(map(str, errors))[:list_cap]}"
        message = payload.get("message") or payload.get("error")
        if message:
            return f"{fallback}: {str(message)[:list_cap]}"
    return fallback
