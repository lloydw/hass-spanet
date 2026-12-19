"""SpaNET on/off status as binary sensors."""
from __future__ import annotations

from homeassistant.components.binary_sensor import (
    BinarySensorDeviceClass,
    BinarySensorEntity,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .const import *
from .entity import SpaEntity

# Coordinator-based: reads are centralised, commands are queued per spa.
PARALLEL_UPDATES = 0

# (name, state key). Names are also part of the unique id.
STATUS_SENSORS = (
    ("Heater", SK_HEATER),
    ("Sanitise", SK_SANITISE),
    ("Sleeping", SK_SLEEPING),
    ("Filtering", SK_FILTERING),
)


def binary_sensor_names(coordinator) -> list[tuple[str, str]]:
    """Every binary sensor (name, state key) this spa provides."""
    names = list(STATUS_SENSORS)
    for k, v in coordinator.get_state(SK_PUMPS).items():
        if not v["hasSwitch"]:
            names.append((f"Pump {k}", f"{SK_PUMPS}.{k}.state"))
    return names


async def async_setup_entry(
    hass: HomeAssistant,
    config_entry: ConfigEntry,
    async_add_entity: AddEntitiesCallback,
) -> None:
    async_add_entity(
        SpaBinarySensor(coordinator, name, key)
        for coordinator in config_entry.runtime_data.coordinators
        for name, key in binary_sensor_names(coordinator)
    )


class SpaBinarySensor(SpaEntity, BinarySensorEntity):
    """Heater, sanitise, sleep, filtering and pump running status."""

    _attr_device_class = BinarySensorDeviceClass.RUNNING

    def __init__(self, coordinator, name, status_id) -> None:
        super().__init__(coordinator, "binary_sensor", name)
        self._status_id = status_id

    @property
    def is_on(self):
        value = self.coordinator.get_state(self._status_id)
        if value is None:
            return None
        if value == "on":
            return True
        if value in ("off", "auto"):
            return False
        try:
            return int(value) == 1
        except (TypeError, ValueError):
            return None
