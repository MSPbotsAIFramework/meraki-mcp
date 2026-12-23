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
"""Adapter between the spec-generated tools and MerakiClient (auth, shard redirects, writes sent once)."""

from typing import Any

import re

from ..api_client import MerakiClient, MerakiCredentials

_SECRETY = re.compile(r"pass|psk|secret|token|key|communit|pin$|credential", re.IGNORECASE)


def _secret_values(o: Any, hit: bool = False, depth: int = 0) -> list[str]:
    """String values sent under secret-looking keys; the vendor's error text may echo them."""
    out: list[str] = []
    if depth > 6:
        return out
    if isinstance(o, dict):
        for k, v in o.items():
            out += _secret_values(v, hit or bool(_SECRETY.search(str(k))), depth + 1)
    elif isinstance(o, list):
        for v in o[:50]:
            out += _secret_values(v, hit, depth + 1)
    elif hit and isinstance(o, str) and len(o) >= 3:
        out.append(o)
    return out


class GeneratedClient:
    def __init__(self, credentials: MerakiCredentials, http_client=None):
        self._client = MerakiClient(credentials, http_client, generated=True)

    async def request(self, method: str, path: str, *, params=None, json_body=None, headers=None, side_effect: bool = False, **_unused: Any) -> Any:
        """Returns the response data; a list with a Link rel=next becomes {"items": [...], "next_cursor": ...}."""
        page = await self._client.request(method, path, params=params, body=json_body, side_effect=side_effect, redact=tuple(_secret_values(json_body)))
        if page.next_cursor and isinstance(page.data, list):
            return {"items": page.data, "next_cursor": page.next_cursor, "paging": "pass next_cursor as startingAfter for the next page"}
        return page.data
