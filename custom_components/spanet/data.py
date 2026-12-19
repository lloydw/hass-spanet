"""Runtime data stored on the SpaNET config entry."""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING

from homeassistant.config_entries import ConfigEntry

if TYPE_CHECKING:
    from .coordinator import Coordinator
    from .spanet import SpaNet


@dataclass
class SpaNetData:
    """The signed-in cloud client and one coordinator per spa."""

    spanet: SpaNet
    coordinators: list[Coordinator] = field(default_factory=list)


type SpaNetConfigEntry = ConfigEntry[SpaNetData]
