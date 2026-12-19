"""Move status entities from the sensor domain to binary_sensor."""
from __future__ import annotations

import logging
import re

from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers import issue_registry as ir

from .binary_sensor import binary_sensor_names
from .const import DOMAIN
from .entity import unique_name

_LOGGER = logging.getLogger(__name__)


def _strip(value: str) -> str:
    return "".join(c for c in value if c.isalnum() or c == "_")


_PUMP1_ID = re.compile(r"^(?P<head>.+_Pump)1(?P<mode>Mode)?$")
_CIRCULATION_NAME = re.compile(r"Pump -1( Mode)?$")


@callback
def async_migrate_circulation_ids(hass: HomeAssistant, entry) -> None:
    """Give circulation-pump entities their own "...Pumpm1" unique id.

    Older versions built "Pump -1" and "Pump 1" ids the same way, so the
    circulation pump used "...Pump1". The original name stored in the
    registry says which pump an entry really is, independent of which
    pumps the cloud reports at this start-up.
    """
    registry = er.async_get(hass)
    for item in er.async_entries_for_config_entry(registry, entry.entry_id):
        match = _PUMP1_ID.match(item.unique_id)
        if not match:
            continue
        is_circulation = (item.translation_key or "").startswith("circulation_pump") or bool(
            _CIRCULATION_NAME.search(item.original_name or "")
        )
        if not is_circulation:
            continue
        new_unique_id = f"{match['head']}m1{match['mode'] or ''}"
        if registry.async_get_entity_id(item.domain, DOMAIN, new_unique_id) is None:
            registry.async_update_entity(item.entity_id, new_unique_id=new_unique_id)


@callback
def async_migrate_binary_sensors(hass: HomeAssistant, entry, coordinators) -> None:
    """Re-register on/off status entities in the binary_sensor domain.

    Earlier versions added them through the sensor platform, so they lived
    at sensor.<name> with "on"/"off" text states. Keep each entity's object
    id, name, icon and disabled state; only the domain changes. A repair
    issue lists the renamed entities so dashboards and automations can be
    updated.
    """
    registry = er.async_get(hass)
    moved: list[str] = []
    for coordinator in coordinators:
        for name, _key in binary_sensor_names(coordinator):
            suffix = _strip(f"{coordinator.spa_id}_{unique_name(name)}")
            old_id = registry.async_get_entity_id("sensor", DOMAIN, f"sensor.{suffix}")
            if old_id is None:
                continue
            old = registry.async_get(old_id)
            new_unique_id = f"binary_sensor.{suffix}"
            if registry.async_get_entity_id("binary_sensor", DOMAIN, new_unique_id) is None:
                new = registry.async_get_or_create(
                    "binary_sensor",
                    DOMAIN,
                    new_unique_id,
                    config_entry=entry,
                    suggested_object_id=old_id.split(".", 1)[1],
                    disabled_by=old.disabled_by,
                    hidden_by=old.hidden_by,
                )
                registry.async_update_entity(
                    new.entity_id,
                    name=old.name,
                    icon=old.icon,
                    area_id=old.area_id,
                    labels=old.labels,
                )
                moved.append(f"{old_id} -> {new.entity_id}")
            registry.async_remove(old_id)

    if moved:
        _LOGGER.warning("SpaNET status entities moved to binary_sensor: %s", ", ".join(moved))
        ir.async_create_issue(
            hass,
            DOMAIN,
            f"binary_sensors_moved_{entry.entry_id}",
            is_fixable=False,
            is_persistent=True,
            severity=ir.IssueSeverity.WARNING,
            translation_key="binary_sensors_moved",
            translation_placeholders={"entities": "\n".join(f"- {m}" for m in moved)},
        )
