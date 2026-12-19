"""Sensor entities."""
from __future__ import annotations

from homeassistant.core import HomeAssistant


async def _setup(hass, entry):
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()


async def test_temperature_sensors_keep_long_term_statistics(hass: HomeAssistant, cloud, config_entry) -> None:
    await _setup(hass, config_entry)
    water = hass.states.get("sensor.test_spa_water_temperature")
    assert water.state == "36.5"
    assert water.attributes["state_class"] == "measurement"
    assert water.attributes["unit_of_measurement"] == "°C"


async def test_zero_degree_water_is_a_reading_not_unknown(hass: HomeAssistant, cloud, config_entry) -> None:
    cloud.responses["/Dashboard/4242"]["currentTemperature"] = 0
    await _setup(hass, config_entry)
    assert hass.states.get("sensor.test_spa_water_temperature").state == "0.0"
