"""The spanet integration."""
from __future__ import annotations

import uuid

import aiohttp

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, callback
from homeassistant.exceptions import ConfigEntryAuthFailed, ConfigEntryNotReady
from homeassistant.const import Platform
from homeassistant.helpers import aiohttp_client
from homeassistant.helpers import device_registry as dr

from .const import CONF_DEVICE_ID, DOMAIN
from .identity import normalize_email
from .migrate import async_migrate_binary_sensors, async_migrate_circulation_ids
from .spanet import SpaNet, SpaNetApiError, SpaNetAuthFailed
from .coordinator import Coordinator
from .data import SpaNetConfigEntry, SpaNetData

PLATFORMS: list[Platform] = [Platform.BINARY_SENSOR, Platform.SENSOR, Platform.CLIMATE, Platform.SWITCH, Platform.SELECT, Platform.FAN, Platform.LIGHT, Platform.NUMBER, Platform.TIME]

async def async_setup_entry(
    hass: HomeAssistant,
    config_entry: SpaNetConfigEntry,
) -> bool:
    """Set up spanet from a config entry."""

    session = aiohttp_client.async_get_clientsession(hass)
    spanet = SpaNet(session)
    if "email" not in config_entry.data or "password" not in config_entry.data:
        config_entry.runtime_data = SpaNetData(spanet)
        return True

    _async_migrate_entry_identity(hass, config_entry)

    try:
        await spanet.authenticate(
            config_entry.data["email"],
            config_entry.data["password"],
            config_entry.data[CONF_DEVICE_ID],
        )
    except SpaNetAuthFailed as exc:
        # Ask the user to sign in again instead of failing silently.
        raise ConfigEntryAuthFailed("SpaNET rejected the saved login") from exc
    except SpaNetApiError as exc:
        # Authentication/device-list HTTP 202 is a temporary service failure.
        # Let Home Assistant retry rather than treating it as bad credentials.
        raise ConfigEntryNotReady(
            f"SpaNET cloud unavailable (HTTP {exc.response.status})"
        ) from exc
    except (aiohttp.ClientError, TimeoutError) as exc:
        raise ConfigEntryNotReady(f"SpaNET cloud unreachable: {exc}") from exc
    # Build an entire ready snapshot before publishing any coordinator.
    # When an API endpoint returns transient 202, first_refresh raises
    # ConfigEntryNotReady and HA retries setup automatically. Keeping the
    # list local prevents a failed multi-spa attempt from publishing
    # partial coordinators.
    ready_spas = []
    for spa in spanet.get_available_spas():
        coordinator = Coordinator(hass, spanet, spa, config_entry)
        await coordinator.async_config_entry_first_refresh()
        ready_spas.append((spa, coordinator))

    device_registry = dr.async_get(hass)
    for spa, coordinator in ready_spas:
        device = device_registry.async_get_or_create(
            config_entry_id=config_entry.entry_id,
            connections={(dr.CONNECTION_NETWORK_MAC, spa["macAddress"])},
            identifiers={
                (DOMAIN, spa["id"]),
            },
            name=spa["name"],
        )
        coordinator.device = device

    config_entry.runtime_data = SpaNetData(
        spanet, [coordinator for _, coordinator in ready_spas]
    )
    async_migrate_circulation_ids(hass, config_entry)
    async_migrate_binary_sensors(
        hass, config_entry, config_entry.runtime_data.coordinators
    )

    await hass.config_entries.async_forward_entry_setups(config_entry, PLATFORMS)

    return True


@callback
def _async_migrate_entry_identity(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """Give older entries a stable SpaNET device id and a unique id.

    Earlier versions generated a new userDeviceId on every Home Assistant
    start, so each restart signed in to SpaNET as another new device.
    """
    data_updates = {}
    if not entry.data.get(CONF_DEVICE_ID):
        data_updates[CONF_DEVICE_ID] = str(uuid.uuid4())
    unique_id = entry.unique_id
    if unique_id is None:
        candidate = normalize_email(entry.data["email"])
        taken = any(
            other.unique_id == candidate
            for other in hass.config_entries.async_entries(DOMAIN)
            if other.entry_id != entry.entry_id
        )
        if not taken:
            unique_id = candidate
    if data_updates or unique_id != entry.unique_id:
        hass.config_entries.async_update_entry(
            entry, data={**entry.data, **data_updates}, unique_id=unique_id
        )


async def async_unload_entry(hass: HomeAssistant, entry: SpaNetConfigEntry) -> bool:
    """Unload a config entry.

    Platforms are unloaded here; the coordinators live on entry.runtime_data
    and their background tasks are tied to the entry, so both go with it.
    """
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
