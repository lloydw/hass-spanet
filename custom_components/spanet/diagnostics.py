"""Diagnostics download for SpaNET (Settings > Devices > Download diagnostics)."""
from __future__ import annotations

from typing import Any

from homeassistant.components.diagnostics import async_redact_data
from homeassistant.core import HomeAssistant

from .const import CONF_DEVICE_ID
from .data import SpaNetConfigEntry

TO_REDACT = {"email", "password", CONF_DEVICE_ID, "macAddress", "unique_id"}


async def async_get_config_entry_diagnostics(
    hass: HomeAssistant, entry: SpaNetConfigEntry
) -> dict[str, Any]:
    """Return the cloud snapshot each spa coordinator holds, minus secrets."""
    runtime = getattr(entry, "runtime_data", None)
    coordinators = getattr(runtime, "coordinators", [])
    return {
        "entry": async_redact_data(
            {"data": dict(entry.data), "options": dict(entry.options), "unique_id": entry.unique_id},
            TO_REDACT,
        ),
        "spas": [
            {
                "config": async_redact_data(dict(c.spa_config), TO_REDACT),
                "last_update_success": c.last_update_success,
                "state": async_redact_data(c.state, TO_REDACT),
            }
            for c in coordinators
        ],
    }
