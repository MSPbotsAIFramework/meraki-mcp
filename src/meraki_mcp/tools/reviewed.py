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
"""Minimal single-item projections for existing inventory, radio and port lists."""

from typing import Annotated
from mcp.types import ToolAnnotations
from pydantic import Field
from ..api_client import MerakiError
from ._common import run_tool

Id = Annotated[str, Field(pattern=r"^[A-Za-z0-9_-]{1,128}$")]
READ = ToolAnnotations(readOnlyHint=True, destructiveHint=False, idempotentHint=True)


def register(mcp, client_factory):
    def read(category):
        return mcp.tool(
            annotations=READ,
            meta={
                "category": category,
                "tags": ["meraki", category],
                "requiresExplicitGrant": False,
            },
        )

    async def lookup(name, path, fields):
        async def action(client):
            try:
                row = await client.get(path)
            except MerakiError as exc:
                raise MerakiError(exc.status_code, "Meraki lookup failed") from None
            except ValueError:
                raise MerakiError(502, "Invalid Meraki response") from None
            if not isinstance(row, dict):
                raise MerakiError(502, "Invalid Meraki record")
            return {
                k: row[k]
                for k in fields.split()
                if type(row.get(k)) in (str, int, bool)
            }

        return await run_tool(name, client_factory, action)

    @read("organizations")
    async def meraki_organizations_inventory_get(
        organization_id: Id, serial: Id
    ) -> str:
        """Get one inventory device by organization ID and serial."""
        return await lookup(
            "meraki_organizations_inventory_get",
            f"organizations/{organization_id}/inventory/devices/{serial}",
            "serial name model networkId productType",
        )

    @read("wireless")
    async def meraki_wireless_rf_profiles_get(network_id: Id, rf_profile_id: Id) -> str:
        """Get an RF profile name and identifiers by network and profile ID."""
        return await lookup(
            "meraki_wireless_rf_profiles_get",
            f"networks/{network_id}/wireless/rfProfiles/{rf_profile_id}",
            "id name networkId",
        )

    @read("wireless")
    async def meraki_wireless_ssids_get(
        network_id: Id, number: Annotated[int, Field(ge=0, le=14)]
    ) -> str:
        """Get SSID name, number and enabled state without any authentication settings."""
        return await lookup(
            "meraki_wireless_ssids_get",
            f"networks/{network_id}/wireless/ssids/{number}",
            "number name enabled",
        )

    @read("switch")
    async def meraki_switch_ports_get(
        serial: Id, port_id: Annotated[str, Field(pattern=r"^[a-zA-Z0-9_-]{1,40}$")]
    ) -> str:
        """Get port name, type and enabled state by switch serial and port ID."""
        return await lookup(
            "meraki_switch_ports_get",
            f"devices/{serial}/switch/ports/{port_id}",
            "portId name enabled type",
        )
