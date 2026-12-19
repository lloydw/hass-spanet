"""SpaNet Sensors"""
from __future__ import annotations
from functools import partial

from homeassistant.components.switch import SwitchEntity, SwitchDeviceClass
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .const import *
from .entity import SpaEntity
from .pump_modes import switch_on_from_status

def partial(callback, arg1):
    async def m(*args):
        return await callback(arg1, *args)

    return m

# Coordinator-based: reads are centralised, commands are queued per spa.
PARALLEL_UPDATES = 0


async def async_setup_entry(
    hass: HomeAssistant,
    config_entry: ConfigEntry,
    async_add_entity: AddEntitiesCallback,
) -> bool:
    entities = []

    for coordinator in config_entry.runtime_data.coordinators:
        for k, v in coordinator.get_state(SK_PUMPS).items():
            # Stage 1: retain the existing switch (and its entity ID) for
            # multi-speed pumps until the V2 command mapping is verified.
            # The detailed reported mode is available as a read-only sensor.
            if v["hasSwitch"] or coordinator.is_forced_single_speed_switch(k, v):
                entities.append(SpaSwitch(coordinator, f"Pump {k}", f"{SK_PUMPS}.{k}.state", partial(coordinator.set_pump, k)))

        lights = SpaSwitch(coordinator, f"Lights", f"{SK_LIGHTS}.state", coordinator.set_lights)
        # The light entity has full control; this on/off switch duplicates
        # it, so new installs get it disabled (existing ones keep theirs).
        lights._attr_entity_registry_enabled_default = False
        entities.append(lights)

        # One-touch sanitise / clean cycle (on = start the 20-min cycle, off = cancel).
        entities.append(SpaSwitch(coordinator, "Sanitise", SK_SANITISE, coordinator.set_sanitise))

        for k, v in coordinator.get_state(SK_SLEEP_TIMERS).items():
            entities.append(SpaSwitch(coordinator, f"Sleep Timer {k}", f"{SK_SLEEP_TIMERS}.{k}.state", partial(coordinator.set_sleep_timer, k)))

        if config_entry.options.get(OPT_ENABLE_HEAT_PUMP, False):
           entities.append(SpaSwitch(coordinator, "Element Boost", SK_ELEMENT_BOOST, coordinator.set_element_boost))

    async_add_entity(entities)

class SpaSwitch(SpaEntity, SwitchEntity):
    """A switch"""

    _attr_device_class = SwitchDeviceClass.SWITCH

    def __init__(self, coordinator, name, state_key, switch_callback) -> None:
        super().__init__(coordinator, "switch", name)
        self._state_key = state_key
        self._switch_callback = switch_callback

    @property
    def is_on(self):
        value = self.coordinator.get_state(self._state_key)
        return switch_on_from_status(value)

    async def async_turn_on(self, **kwargs):
        await self._switch_callback("on")

    async def async_turn_off(self, **kwargs):
        await self._switch_callback("off")

    def entity_default_value(self):
        """Return False as the default value for this entity type."""
        return False
