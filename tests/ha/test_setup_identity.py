"""Setup, stable device identity, unique id and re-authentication."""
from __future__ import annotations

from pytest_homeassistant_custom_component.common import MockConfigEntry

from homeassistant.config_entries import SOURCE_REAUTH, ConfigEntryState
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType

from custom_components.spanet.const import DOMAIN
from custom_components.spanet.spanet import SpaNetAuthFailed

from conftest import EMAIL


async def test_setup_loads_entry(hass: HomeAssistant, cloud, config_entry) -> None:
    assert await hass.config_entries.async_setup(config_entry.entry_id)
    await hass.async_block_till_done()
    assert config_entry.state is ConfigEntryState.LOADED
    assert hass.states.get("climate.test_spa") is not None


async def test_device_id_is_stable_across_reloads(hass: HomeAssistant, cloud, config_entry) -> None:
    assert await hass.config_entries.async_setup(config_entry.entry_id)
    await hass.async_block_till_done()
    assert await hass.config_entries.async_reload(config_entry.entry_id)
    await hass.async_block_till_done()
    assert cloud.login_device_ids == ["fixed-device-id", "fixed-device-id"]


async def test_legacy_entry_gets_device_id_and_unique_id(hass: HomeAssistant, cloud) -> None:
    # Entries created by older versions stored only email and password.
    entry = MockConfigEntry(domain=DOMAIN, data={"email": "Owner@Example.com ", "password": "secret"})
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()

    device_id = entry.data["device_id"]
    assert device_id
    assert entry.unique_id == EMAIL

    assert await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()
    assert entry.data["device_id"] == device_id
    assert cloud.login_device_ids == [device_id, device_id]


async def test_rejected_login_at_setup_starts_reauth(hass: HomeAssistant, cloud, config_entry) -> None:
    cloud.login_error = SpaNetAuthFailed()
    assert not await hass.config_entries.async_setup(config_entry.entry_id)
    await hass.async_block_till_done()
    assert config_entry.state is ConfigEntryState.SETUP_ERROR
    flows = hass.config_entries.flow.async_progress()
    assert [f["context"]["source"] for f in flows] == [SOURCE_REAUTH]


async def test_reauth_flow_updates_password(hass: HomeAssistant, cloud, config_entry) -> None:
    result = await config_entry.start_reauth_flow(hass)
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "reauth_confirm"

    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {"password": "new-secret"}
    )
    await hass.async_block_till_done()
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "reauth_successful"
    assert config_entry.data["password"] == "new-secret"
    assert config_entry.data["device_id"] == "fixed-device-id"


async def test_reauth_flow_rejects_wrong_password(hass: HomeAssistant, cloud, config_entry) -> None:
    result = await config_entry.start_reauth_flow(hass)
    cloud.login_error = SpaNetAuthFailed()
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {"password": "still-wrong"}
    )
    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {"base": "invalid_auth"}
    assert config_entry.data["password"] == "secret"


async def test_same_account_cannot_be_added_twice(hass: HomeAssistant, cloud, config_entry) -> None:
    from homeassistant import config_entries

    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_USER}
    )
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {"email": "OWNER@example.com", "password": "x"}
    )
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "already_configured"


async def test_login_rejected_while_running_starts_reauth(hass: HomeAssistant, cloud, config_entry) -> None:
    """A refresh token and password that stop working surface as a repair, not log spam."""
    import time

    assert await hass.config_entries.async_setup(config_entry.entry_id)
    await hass.async_block_till_done()

    coordinator = config_entry.runtime_data.coordinators[0]
    # Expire the access token, make the refresh and the fresh login fail.
    coordinator.spanet.token_source.token_data["expires_at"] = int(time.time()) - 10
    cloud.login_error = SpaNetAuthFailed()

    async def reject_refresh():
        raise SpaNetAuthFailed()

    coordinator.spanet.token_source._refresh = reject_refresh
    for task in coordinator.tasks:
        task.trigger()
    await coordinator.async_refresh()
    await hass.async_block_till_done()

    flows = hass.config_entries.flow.async_progress()
    assert [f["context"]["source"] for f in flows] == [SOURCE_REAUTH]


async def test_rate_limited_login_at_setup_retries_instead_of_reauth(hass: HomeAssistant, cloud, config_entry) -> None:
    from homeassistant.config_entries import ConfigEntryState
    from conftest import api_error

    cloud.login_error = api_error(429)
    await hass.config_entries.async_setup(config_entry.entry_id)
    await hass.async_block_till_done()
    assert config_entry.state is ConfigEntryState.SETUP_RETRY
    assert not hass.config_entries.flow.async_progress()
