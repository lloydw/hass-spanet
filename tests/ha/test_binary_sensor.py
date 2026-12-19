"""Status binary sensors and the move from the sensor domain."""
from __future__ import annotations

from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers import issue_registry as ir

from custom_components.spanet.const import DOMAIN


async def _setup(hass, entry):
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()


async def test_status_sensors_are_binary_sensors(hass: HomeAssistant, cloud, config_entry) -> None:
    await _setup(hass, config_entry)
    heater = hass.states.get("binary_sensor.test_spa_heater")
    assert heater.state == "on"
    assert heater.attributes["device_class"] == "running"
    assert hass.states.get("binary_sensor.test_spa_filtering").state == "off"
    assert hass.states.get("binary_sensor.test_spa_circulation_pump").state == "on"
    assert hass.states.get("sensor.test_spa_heater") is None
    assert not ir.async_get(hass).issues


async def test_old_sensor_entities_move_and_keep_settings(hass: HomeAssistant, cloud, config_entry) -> None:
    registry = er.async_get(hass)
    old = registry.async_get_or_create(
        "sensor", DOMAIN, "sensor.4242_Heater",
        suggested_object_id="spa_heater", config_entry=config_entry,
    )
    registry.async_update_entity(old.entity_id, name="Spa heating element", icon="mdi:fire")
    registry.async_get_or_create(
        "sensor", DOMAIN, "sensor.4242_Sleeping",
        suggested_object_id="spa_sleeping", config_entry=config_entry,
        disabled_by=er.RegistryEntryDisabler.USER,
    )

    await _setup(hass, config_entry)

    assert registry.async_get("sensor.spa_heater") is None
    new = registry.async_get("binary_sensor.spa_heater")
    assert new.unique_id == "binary_sensor.4242_Heater"
    assert new.name == "Spa heating element"
    assert new.icon == "mdi:fire"
    assert hass.states.get("binary_sensor.spa_heater").state == "on"
    assert registry.async_get("binary_sensor.spa_sleeping").disabled_by is er.RegistryEntryDisabler.USER

    issue = ir.async_get(hass).async_get_issue(DOMAIN, f"binary_sensors_moved_{config_entry.entry_id}")
    assert issue is not None
    assert "sensor.spa_heater -> binary_sensor.spa_heater" in issue.translation_placeholders["entities"]


async def test_migration_runs_once(hass: HomeAssistant, cloud, config_entry) -> None:
    registry = er.async_get(hass)
    registry.async_get_or_create(
        "sensor", DOMAIN, "sensor.4242_Heater",
        suggested_object_id="spa_heater", config_entry=config_entry,
    )
    await _setup(hass, config_entry)
    assert await hass.config_entries.async_reload(config_entry.entry_id)
    await hass.async_block_till_done()
    assert registry.async_get("binary_sensor.spa_heater") is not None
    assert registry.async_get("binary_sensor.spa_heater_2") is None
