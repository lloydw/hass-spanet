"""Climate entity: temperatures, presets and the native temperature API."""
from __future__ import annotations

import pytest

from homeassistant.components.climate import ClimateEntity
from homeassistant.core import HomeAssistant

ENTITY = "climate.test_spa"


async def _setup(hass, entry):
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()


async def test_state_and_temperatures(hass: HomeAssistant, cloud, config_entry) -> None:
    await _setup(hass, config_entry)
    state = hass.states.get(ENTITY)
    assert state.state == "auto"
    assert state.attributes["current_temperature"] == 36.5
    assert state.attributes["temperature"] == 38.0
    assert state.attributes["hvac_action"] == "heating"


async def test_operation_modes_are_presets(hass: HomeAssistant, cloud, config_entry) -> None:
    await _setup(hass, config_entry)
    state = hass.states.get(ENTITY)
    assert state.attributes["preset_modes"] == ["normal", "economy", "away", "weekend"]
    assert state.attributes["preset_mode"] == "normal"

    await hass.services.async_call(
        "climate", "set_preset_mode", {"entity_id": ENTITY, "preset_mode": "economy"}, blocking=True
    )
    await hass.async_block_till_done()
    assert cloud.puts("/Settings/OperationMode/") == [("/Settings/OperationMode/4242", {"mode": 2})]
    assert hass.states.get(ENTITY).attributes["preset_mode"] == "economy"
    assert hass.states.get("select.test_spa_operation_mode").state == "Economy"


async def test_set_temperature_sends_tenths(hass: HomeAssistant, cloud, config_entry) -> None:
    await _setup(hass, config_entry)
    await hass.services.async_call(
        "climate", "set_temperature", {"entity_id": ENTITY, "temperature": 36.6}, blocking=True
    )
    await hass.async_block_till_done()
    assert cloud.puts("/Dashboard/") == [("/Dashboard/4242", {"temperature": 366})]


@pytest.mark.skipif(
    not hasattr(ClimateEntity, "native_current_temperature"),
    reason="native climate temperature API arrived in Home Assistant 2026.12",
)
async def test_no_deprecated_climate_api(hass: HomeAssistant, cloud, config_entry, caplog) -> None:
    await _setup(hass, config_entry)
    assert hass.states.get(ENTITY).attributes["current_temperature"] == 36.5
    assert "deprecated" not in caplog.text
