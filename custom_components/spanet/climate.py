"""SpaNET water heater exposed as a climate entity."""
from __future__ import annotations

from typing import Any

from homeassistant.components.climate import (
    ATTR_TEMPERATURE,
    ClimateEntity,
    ClimateEntityFeature,
    HVACAction,
    HVACMode,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import UnitOfTemperature
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .const import *
from .entity import SpaEntity

# Home Assistant 2026.12 moved climate temperatures to a native_* API and
# deprecated the old names (removed in 2027.11). Older cores only know the
# old names, so serve whichever API the running core provides.
NATIVE_TEMPERATURE_API = hasattr(ClimateEntity, "native_current_temperature")

# The spa's operation modes, offered as climate presets (lower-case keys,
# translated in strings.json).
PRESET_MODES = [mode.lower() for mode in OPERATION_MODES[1:]]


# Coordinator-based: reads are centralised, commands are queued per spa.
PARALLEL_UPDATES = 0


async def async_setup_entry(
    hass: HomeAssistant,
    config_entry: ConfigEntry,
    async_add_entity: AddEntitiesCallback,
) -> bool:
    entities = []

    for coordinator in config_entry.runtime_data.coordinators:
        entities += [
            SpaClimate(coordinator),
        ]

    async_add_entity(entities)


class SpaClimate(SpaEntity, ClimateEntity):
    _attr_hvac_modes = [HVACMode.AUTO]
    _attr_hvac_mode = HVACMode.AUTO
    _attr_supported_features = (
        ClimateEntityFeature.TARGET_TEMPERATURE | ClimateEntityFeature.PRESET_MODE
    )
    _attr_preset_modes = PRESET_MODES
    _attr_target_temperature_step = 0.2
    _attr_max_temp = 41.0
    _attr_min_temp = 5
    if NATIVE_TEMPERATURE_API:
        _attr_native_temperature_unit = UnitOfTemperature.CELSIUS
    else:
        _attr_temperature_unit = UnitOfTemperature.CELSIUS

    def __init__(self, coordinator) -> None:
        super().__init__(coordinator, "climate", "Climate")
        # The main feature of the device: named after the spa itself.
        self._attr_name = None
        self._attr_translation_key = "spa"

    @property
    def hvac_action(self) -> HVACAction | str | None:
        status = self.coordinator.get_state_numeric(SK_HEATER)
        if status is None:
            return None
        return HVACAction.HEATING if status == 1 else HVACAction.IDLE

    @property
    def native_current_temperature(self) -> float | None:
        return self.coordinator.get_state_numeric(SK_WATERTEMP, divisor=10)

    @property
    def native_target_temperature(self) -> float | None:
        return self.coordinator.get_state_numeric(SK_SETTEMP, divisor=10)

    if not NATIVE_TEMPERATURE_API:

        @property
        def current_temperature(self) -> float | None:
            return self.native_current_temperature

        @property
        def target_temperature(self) -> float | None:
            return self.native_target_temperature

    @property
    def preset_mode(self) -> str | None:
        mode = self.coordinator.state.get(SK_OPERATION_MODE)
        if isinstance(mode, str) and mode.lower() in PRESET_MODES:
            return mode.lower()
        return None

    async def async_set_preset_mode(self, preset_mode: str) -> None:
        await self.coordinator.set_operation_mode(preset_mode.capitalize())

    async def async_set_hvac_mode(self, hvac_mode: HVACMode) -> None:
        """The spa controller has a single, always-on heating mode."""

    async def async_set_temperature(self, **kwargs: Any) -> None:
        """Set new target temperature (the API takes tenths of a degree)."""
        await self.coordinator.set_temperature(round(kwargs[ATTR_TEMPERATURE] * 10))
