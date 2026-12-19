"""Diagnostics must help debugging without leaking credentials."""
from __future__ import annotations

import json

from homeassistant.core import HomeAssistant

from custom_components.spanet.diagnostics import async_get_config_entry_diagnostics


async def test_diagnostics_redacts_credentials(hass: HomeAssistant, cloud, config_entry) -> None:
    assert await hass.config_entries.async_setup(config_entry.entry_id)
    await hass.async_block_till_done()

    diag = await async_get_config_entry_diagnostics(hass, config_entry)
    text = json.dumps(diag)
    for secret in ("owner@example.com", "secret", "fixed-device-id", "AA:BB:CC:DD:EE:FF"):
        assert secret not in text
    spa = diag["spas"][0]
    assert spa["config"]["name"] == "Test Spa"
    assert spa["state"]["currentTemperature"] == 365
    assert spa["last_update_success"] is True
