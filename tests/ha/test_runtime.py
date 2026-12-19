"""Runtime data, multiple accounts and tolerance of partial cloud replies."""
from __future__ import annotations

from pytest_homeassistant_custom_component.common import MockConfigEntry

from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er

from custom_components.spanet.const import DOMAIN


async def test_two_accounts_do_not_duplicate_entities(hass: HomeAssistant, cloud, config_entry, caplog) -> None:
    """Each entry only creates entities for its own spas."""
    assert await hass.config_entries.async_setup(config_entry.entry_id)
    await hass.async_block_till_done()
    registry = er.async_get(hass)
    first = len(er.async_entries_for_config_entry(registry, config_entry.entry_id))
    assert first > 0

    cloud.responses["/Devices"] = {"devices": [{"id": 4243, "name": "Second Spa", "macAddress": "AA:BB:CC:DD:EE:00"}]}
    for path, body in list(cloud.responses.items()):
        if "4242" in path:
            cloud.responses[path.replace("4242", "4243")] = body
    second = MockConfigEntry(
        domain=DOMAIN,
        data={"email": "other@example.com", "password": "x", "device_id": "d2"},
        unique_id="other@example.com",
    )
    second.add_to_hass(hass)
    assert await hass.config_entries.async_setup(second.entry_id)
    await hass.async_block_till_done()

    assert len(er.async_entries_for_config_entry(registry, config_entry.entry_id)) == first
    assert len(er.async_entries_for_config_entry(registry, second.entry_id)) == first
    assert second.state is ConfigEntryState.LOADED
    # Before runtime_data, the second entry also tried to add the first
    # entry's spas and Home Assistant rejected them as duplicates.
    assert "does not generate unique IDs" not in caplog.text


async def test_unload_and_reload(hass: HomeAssistant, cloud, config_entry) -> None:
    assert await hass.config_entries.async_setup(config_entry.entry_id)
    await hass.async_block_till_done()
    assert await hass.config_entries.async_unload(config_entry.entry_id)
    await hass.async_block_till_done()
    assert config_entry.state is ConfigEntryState.NOT_LOADED
    assert await hass.config_entries.async_setup(config_entry.entry_id)
    await hass.async_block_till_done()
    assert config_entry.state is ConfigEntryState.LOADED


async def test_missing_power_save_does_not_break_setup(hass: HomeAssistant, cloud, config_entry, caplog) -> None:
    summary = cloud.responses["/Information/4242"]["information"]["settingsSummary"]
    summary["powersaveTimer"] = {}
    summary["operationMode"] = None
    await hass.config_entries.async_setup(config_entry.entry_id)
    await hass.async_block_till_done()
    # The startup guard waits for the missing values instead of crashing
    # inside the parser with TypeError/AttributeError.
    assert config_entry.state is ConfigEntryState.SETUP_RETRY
    assert "TypeError" not in caplog.text
    assert "AttributeError" not in caplog.text
