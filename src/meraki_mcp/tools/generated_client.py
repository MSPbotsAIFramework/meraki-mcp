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

from ..api_client import MerakiClient, MerakiCredentials


class GeneratedClient:
    def __init__(self, credentials: MerakiCredentials, http_client=None):
        self._client = MerakiClient(credentials, http_client, generated=True)

    async def request(self, method: str, path: str, *, params=None, json_body=None, headers=None, **_unused: Any) -> Any:
        """Returns the response data; a list with a Link rel=next becomes {"items": [...], "next_cursor": ...}."""
        page = await self._client.request(method, path, params=params, body=json_body)
        if page.next_cursor and isinstance(page.data, list):
            return {"items": page.data, "next_cursor": page.next_cursor, "paging": "pass next_cursor as startingAfter for the next page"}
        return page.data
