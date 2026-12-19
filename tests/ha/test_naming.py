"""Entity naming: device-prefixed translated names, stable ids."""
from __future__ import annotations

from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er

from custom_components.spanet.const import DOMAIN


async def _setup(hass, entry):
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()


async def test_names_come_from_device_and_translations(hass: HomeAssistant, cloud, config_entry) -> None:
    await _setup(hass, config_entry)
    assert hass.states.get("climate.test_spa").name == "Test Spa"
    assert hass.states.get("sensor.test_spa_water_temperature").name == "Test Spa Water temperature"
    assert hass.states.get("switch.test_spa_pump_1").name == "Test Spa Pump 1"
    assert hass.states.get("switch.test_spa_sleep_timer_1").name == "Test Spa Sleep timer 1"
    assert hass.states.get("select.test_spa_operation_mode").name == "Test Spa Operation mode"


async def test_circulation_pump_is_named(hass: HomeAssistant, cloud, config_entry) -> None:
    """SpaNET reports the circulation pump as number -1 ("Pump -1")."""
    await _setup(hass, config_entry)
    registry = er.async_get(hass)
    entity_id = registry.async_get_entity_id("binary_sensor", DOMAIN, "binary_sensor.4242_Pumpm1")
    assert entity_id == "binary_sensor.test_spa_circulation_pump"
    assert hass.states.get(entity_id).name == "Test Spa Circulation pump"


async def test_duplicate_lights_switch_disabled_for_new_installs(hass: HomeAssistant, cloud, config_entry) -> None:
    await _setup(hass, config_entry)
    registry = er.async_get(hass)
    entry = registry.async_get(registry.async_get_entity_id("switch", DOMAIN, "switch.4242_Lights"))
    assert entry.disabled_by is er.RegistryEntryDisabler.INTEGRATION
    assert hass.states.get("light.test_spa_lights").state == "off"


async def test_existing_entity_ids_are_kept(hass: HomeAssistant, cloud, config_entry) -> None:
    registry = er.async_get(hass)
    registry.async_get_or_create(
        "switch", DOMAIN, "switch.4242_Lights",
        suggested_object_id="legacy_lights", config_entry=config_entry,
    )
    registry.async_get_or_create(
        "sensor", DOMAIN, "sensor.4242_Pump1",
        suggested_object_id="spa_pump1", config_entry=config_entry,
        original_name="Test Spa Pump -1",
    )
    await _setup(hass, config_entry)
    assert hass.states.get("switch.legacy_lights") is not None
    # Status sensors moved domain but keep their object id.
    assert hass.states.get("binary_sensor.spa_pump1") is not None


async def test_every_entity_has_a_translated_name(hass: HomeAssistant, cloud, config_entry) -> None:
    await _setup(hass, config_entry)
    registry = er.async_get(hass)
    entries = er.async_entries_for_config_entry(registry, config_entry.entry_id)
    assert entries
    for entry in entries:
        if entry.domain == "climate" or entry.disabled_by:
            continue
        name = hass.states.get(entry.entity_id).name
        assert name.startswith("Test Spa ") and "{" not in name, (entry.entity_id, name)


async def test_pump_1_and_circulation_pump_both_exist(hass: HomeAssistant, cloud, config_entry, caplog) -> None:
    """Pump 1 and pump -1 used to share one unique id; the second was dropped."""
    pumps = cloud.responses["/PumpsAndBlower/Get/4242"]["pumpAndBlower"]["pumps"]
    pumps[0]["canSwitchOn"] = False  # pump 1 becomes a status-only binary sensor too
    await _setup(hass, config_entry)
    registry = er.async_get(hass)
    assert registry.async_get_entity_id("binary_sensor", DOMAIN, "binary_sensor.4242_Pump1") == "binary_sensor.test_spa_pump_1"
    assert registry.async_get_entity_id("binary_sensor", DOMAIN, "binary_sensor.4242_Pumpm1") == "binary_sensor.test_spa_circulation_pump"
    assert "does not generate unique IDs" not in caplog.text


async def test_user_given_names_are_kept(hass: HomeAssistant, cloud, config_entry) -> None:
    registry = er.async_get(hass)
    entry = registry.async_get_or_create(
        "switch", DOMAIN, "switch.4242_Pump1", suggested_object_id="spa_pump1", config_entry=config_entry
    )
    registry.async_update_entity(entry.entity_id, name="Jets")
    await _setup(hass, config_entry)
    # Home Assistant decides whether the device name is prefixed (newer
    # cores add it); the user's name itself must survive.
    assert hass.states.get("switch.spa_pump1").name.endswith("Jets")


async def test_circulation_pump_id_does_not_depend_on_other_pumps(hass: HomeAssistant, cloud, config_entry) -> None:
    """With pump 1 missing from the reply, pump -1 must not take pump 1's id."""
    pumps = cloud.responses["/PumpsAndBlower/Get/4242"]["pumpAndBlower"]["pumps"]
    pumps[:] = [p for p in pumps if str(p["pumpNumber"]) != "1"]
    await _setup(hass, config_entry)
    registry = er.async_get(hass)
    assert registry.async_get_entity_id("binary_sensor", DOMAIN, "binary_sensor.4242_Pump1") is None
    assert registry.async_get_entity_id("binary_sensor", DOMAIN, "binary_sensor.4242_Pumpm1") == "binary_sensor.test_spa_circulation_pump"


async def test_old_circulation_entries_get_their_own_id(hass: HomeAssistant, cloud, config_entry) -> None:
    """Old ids "...Pump1" are re-keyed by the stored original name, keeping entity ids."""
    registry = er.async_get(hass)
    circ = registry.async_get_or_create(
        "binary_sensor", DOMAIN, "binary_sensor.4242_Pump1", suggested_object_id="spa_pump1",
        config_entry=config_entry, original_name="Circulation pump",
        translation_key="circulation_pump",
    )
    jets = registry.async_get_or_create(
        "switch", DOMAIN, "switch.4242_Pump1", suggested_object_id="spa_jets",
        config_entry=config_entry, original_name="Test Spa Pump 1",
    )
    old_sensor = registry.async_get_or_create(
        "sensor", DOMAIN, "sensor.4242_Pump1Mode", suggested_object_id="spa_circ_mode",
        config_entry=config_entry, original_name="Test Spa Pump -1 Mode",
    )
    await _setup(hass, config_entry)
    assert registry.async_get(jets.entity_id).unique_id == "switch.4242_Pump1"
    assert registry.async_get(circ.entity_id).unique_id == "binary_sensor.4242_Pumpm1"
    assert hass.states.get("binary_sensor.spa_pump1").state == "on"
    assert registry.async_get(old_sensor.entity_id).unique_id == "sensor.4242_Pumpm1Mode"
