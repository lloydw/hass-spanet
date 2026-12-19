import asyncio
from collections.abc import Coroutine
from .pump_modes import normalize_pump_mode
from .pump_readback import readback_until_confirmed
from typing import Any
import logging
from datetime import timedelta
from homeassistant.exceptions import ConfigEntryAuthFailed
from homeassistant.helpers.update_coordinator import (
    DataUpdateCoordinator,
    UpdateFailed,
)
from .const import *
from .spanet import SpaNetApiError, SpaNetAuthFailed, SpaNetException
from .scheduler import Scheduler
from .pump_options import (
    configured_mode,
    user_confirmed_unverified_two_speed,
    allows_two_speed_control,
)
from .startup import missing_startup_keys

logger = logging.getLogger(__name__)

class Coordinator(DataUpdateCoordinator):
    """My custom coordinator."""

    def __init__(self, hass, spanet, spa_config, config_entry):
        """Initialize my coordinator."""
        super().__init__(
            hass,
            logger,
            name=spa_config["name"],
            update_interval=timedelta(seconds=60),
        )
        self.spanet = spanet
        self.spa_config = spa_config
        self.config_entry = config_entry
        self.state = {}
        self.spa = None
        self._initial_state_ready = False
        self._pump_mode_versions = {}

        self.scheduler = Scheduler(fatal_exceptions=(SpaNetAuthFailed,))

        # Retain existing scheduler tasks and normal polling intervals.
        self.dashboard_task = self.scheduler.add_task(120, self.update_dashboard)
        self.pumps_task = self.scheduler.add_task(300, self.update_pumps)
        self.tasks = [
            self.dashboard_task,
            self.pumps_task,
            self.scheduler.add_task(1200, self.update_information),
            self.scheduler.add_task(1200, self.update_lights),
            self.scheduler.add_task(1200, self.update_filtration),
            self.scheduler.add_task(1200, self.update_settings),
        ]

    @property
    def spa_name(self):
        return self.spa_config["name"]

    @property
    def spa_id(self):
        return self.spa_config["id"]

    def queue_refresh(self):
        # Match upstream: on failed API writes, reschedule all existing tasks.
        for task in self.tasks:
            task.trigger()

    def is_forced_single_speed_switch(self, key: str, pump) -> bool:
        """Add an On/Off switch only on explicit manual single-speed choice.

        Default auto retains upstream switch eligibility exactly unchanged.
        """
        from .pump_options import PUMP_CONTROL_SINGLE
        return (
            configured_mode(self.config_entry.options, self.spa_id, str(key))
            == PUMP_CONTROL_SINGLE
            and bool(pump.get("canSwitchOn"))
        )

    def is_pump_mode_control_enabled(self, key: str, pump=None) -> bool:
        """Resolve per-spa GUI preference; do not change legacy switches."""
        if pump is None:
            pump = self.get_state(f"{SK_PUMPS}.{key}")
        options = self.config_entry.options
        return allows_two_speed_control(
            pump,
            configured_mode(options, self.spa_id, str(key)),
            user_confirmed_unverified_two_speed(options, self.spa_id, str(key)),
        )

    def get_state(self, key: str, sub_key=None):
        obj = self.state
        path = key.split('.')
        if sub_key is not None:
            path.append(sub_key)
        try:
            for p in path:
                obj = obj[p]
            return obj
        except (KeyError, IndexError) as exc:
            logger.error("Failed to load data for status key %s", key, exc_info=exc)
            logger.debug("Status: %s", self.state)
            raise

    def get_state_numeric(self, key: str, divisor=1):
        value = self.get_state(key)
        if value is None:
            return None
        return int(value) / divisor

    async def set_temperature(self, temp: int):
        self.state[SK_SETTEMP] = temp
        self.run_background(self.spa.set_temperature(temp))
        logger.debug(f"SET TEMP: {temp} -> {self.state}")
        self.async_update_listeners()

    async def set_pump(self, key: str, state: str):
        """Preserve legacy switches, but route known two-speed pumps safely.

        On a confirmed two-speed pump with Auto, the legacy "on" command
        is not a pump mode. Use Auto/Off via the same verified mode path,
        keeping the original switch entity ID and single-speed semantics.
        """
        pump = self.get_state(f"{SK_PUMPS}.{key}")
        if (
            pump.get("speeds") == 2
            and pump.get("auto")
            and self.is_pump_mode_control_enabled(key, pump)
            and state in ("on", "off")
        ):
            mode = "auto" if state == "on" else "off"
            await self.set_pump_mode(key, mode)
            return

        # Single-speed, explicitly forced single-speed, and pumps without
        # Auto retain the original upstream On/Off behaviour and API payload.
        pump["state"] = state
        self.run_background(self.spa.set_pump(pump["apiId"], state))
        logger.debug(f"SET PUMP {key}: {state} -> {self.state}")
        self.async_update_listeners()

    async def set_pump_mode(self, key: str, mode: str):
        """Optimistic UI update; submit command and verify cloud state after 5s.

        Two-speed SmartLINK commands require pumpVariableSpeed=5. Preserve the
        original switch's parameter of 0 for backwards compatibility.
        """
        pump = self.get_state(f"{SK_PUMPS}.{key}")
        if not self.is_pump_mode_control_enabled(key, pump):
            raise ValueError("Two-speed control is not enabled for this pump")
        if mode not in ("off", "low", "high", "auto"):
            raise ValueError(f"Unsupported SpaNET pump mode: {mode!r}")
        if mode == "auto" and not pump.get("auto"):
            raise ValueError("This pump does not support automatic mode")

        # Reuse upstream's single background worker; do not block the UI or
        # create a separate worker just to verify the mode.
        self._pump_mode_versions[key] = self._pump_mode_versions.get(key, 0) + 1
        version = self._pump_mode_versions[key]
        pump["state"] = mode
        self.run_background(
            self._async_set_and_verify_pump_mode(key, pump["apiId"], mode, version)
        )
        logger.debug("SET PUMP %s MODE %s (optimistic) -> %s", key, mode, self.state)
        self.async_update_listeners()

    async def _async_set_and_verify_pump_mode(
        self, key: str, api_id: str, mode: str, version: int
    ) -> None:
        """Wait for PUT, then reconcile against fresh cloud GETs (5s, +15s)."""
        await self.spa.set_pump(api_id, mode, 5)
        if self._pump_mode_versions.get(key) != version:
            return  # A newer command superseded this one.

        async def refresh_pumps() -> None:
            if self._pump_mode_versions.get(key) != version:
                raise asyncio.CancelledError()
            # Unlike an optimistic cached state, a successful update_pumps
            # call MUST fetch a fresh pump snapshot from the API. On HTTP 202,
            # the exception propagates to our bounded retry helper.
            await self.update_pumps(expected_mode_command=(key, version))
            self.async_update_listeners()

        confirmed = await readback_until_confirmed(
            mode,
            lambda: normalize_pump_mode(
                self.get_state(f"{SK_PUMPS}.{key}.state")
            ),
            refresh_pumps,
        )
        if self._pump_mode_versions.get(key) != version:
            return
        if not confirmed:
            logger.warning(
                "Pump %s requested mode %s not confirmed by fresh cloud "
                "GET within 5s + 15s; latest reported state retained",
                key, mode,
            )

    async def set_lights(self, state: str):
        lights = self.get_state(f"{SK_LIGHTS}")
        lights["state"] = state
        self.run_background(self.spa.set_light_status(lights["apiId"], 1 if state == "on" else 0))
        logger.debug(f"SET LIGHTS: {state} -> {self.state}")
        self.async_update_listeners()

    async def set_light_brightness(self, level: int):
        lights = self.get_state(SK_LIGHTS)
        lights["brightness"] = level
        self.run_background(self.spa.set_light_brightness(lights["apiId"], level))
        logger.debug(f"SET LIGHT BRIGHTNESS: {level} -> {self.state}")
        self.async_update_listeners()

    async def set_light_colour(self, colour: str):
        lights = self.get_state(SK_LIGHTS)
        lights["colour"] = colour
        self.run_background(self.spa.set_light_colour(lights["apiId"], colour))
        logger.debug(f"SET LIGHT COLOUR: {colour} -> {self.state}")
        self.async_update_listeners()

    async def set_light_mode(self, mode: str):
        lights = self.get_state(SK_LIGHTS)
        lights["mode"] = mode
        self.run_background(self.spa.set_light_mode(lights["apiId"], mode))
        logger.debug(f"SET LIGHT MODE: {mode} -> {self.state}")
        self.async_update_listeners()

    async def set_light_speed(self, speed: int):
        lights = self.get_state(SK_LIGHTS)
        lights["speed"] = speed
        self.run_background(self.spa.set_light_speed(lights["apiId"], speed))
        logger.debug(f"SET LIGHT SPEED: {speed} -> {self.state}")
        self.async_update_listeners()

    async def set_operation_mode(self, mode: str):
        if mode not in OPERATION_MODES[1:]:
            raise ValueError(f"Unknown SpaNET operation mode: {mode!r}")
        modeIndex = OPERATION_MODES.index(mode)

        self.run_background(self.spa.set_operation_mode(modeIndex))
        self.state[SK_OPERATION_MODE] = mode
        logger.debug(f"SET OPERATION MODE: {mode} -> {self.state}")
        self.async_update_listeners()

    async def set_power_save(self, mode: str):
        if mode not in POWER_SAVE[1:]:
            raise ValueError(f"Unknown SpaNET power save mode: {mode!r}")
        modeIndex = POWER_SAVE.index(mode)

        self.run_background(self.spa.set_power_save(modeIndex))
        self.state[SK_POWER_SAVE] = mode
        logger.debug(f"SET POWER SAVE: {mode} -> {self.state}")
        self.async_update_listeners()

    async def set_sleep_timer(self, key: str, value: str):
        timer = self.get_state(f"{SK_SLEEP_TIMERS}.{key}")
        timer["state"] = value
        self.run_background(self.spa.set_sleep_timer(timer["apiId"], value == "on"))
        logger.debug(f"SET SLEEP TIMER {key}: {value} -> {self.state}")
        self.async_update_listeners()

    async def set_heat_pump(self, mode: str):
        if mode not in HEAT_PUMP:
            raise ValueError(f"Unknown SpaNET heat pump mode: {mode!r}")
        modeIndex = HEAT_PUMP.index(mode)

        self.run_background(self.spa.set_heat_pump(modeIndex))
        self.state[SK_HEAT_PUMP] = mode
        logger.debug(f"SET HEAT PUMP: {mode} -> {self.state}")
        self.async_update_listeners()

    async def set_element_boost(self, value: str):
        self.run_background(self.spa.set_element_boost(1 if value == "on" else 0))
        self.state[SK_ELEMENT_BOOST] = value
        logger.debug(f"SET ELEMENT BOOST: {value} -> {self.state}")
        self.async_update_listeners()

    async def set_blower_mode(self, mode_id: int, speed: int = 0):
        # modeId: 1 = off, 2 = variable (speed 1-5), 3 = ramp.
        blower = self.get_state(SK_BLOWER)
        self.run_background(self.spa.set_blower(blower["apiId"], mode_id, speed))
        blower["status"] = BLOWER_MODE_TO_STATUS.get(mode_id, blower.get("status"))
        if mode_id == BLOWER_MODE_VARIABLE and speed:
            blower["speed"] = speed
        logger.debug(f"SET BLOWER: mode={mode_id} speed={speed} -> {self.state}")
        self.async_update_listeners()

    async def set_sanitise(self, value: str):
        on = value == "on"
        self.run_background(self.spa.set_sanitise(on))
        self.state[SK_SANITISE] = 1 if on else 0
        logger.debug(f"SET SANITISE: {value} -> {self.state}")
        self.async_update_listeners()

    async def set_filtration_runtime(self, value: int):
        self.state[SK_FILT_RUNTIME] = int(value)
        self.run_background(self.spa.set_filtration("totalRuntime", int(value)))
        logger.debug(f"SET FILTRATION RUNTIME: {value} -> {self.state}")
        self.async_update_listeners()

    async def set_filtration_interval(self, value: str):
        self.state[SK_FILT_INTERVAL] = str(value)
        self.run_background(self.spa.set_filtration("inBetweenCycles", int(value)))
        logger.debug(f"SET FILTRATION INTERVAL: {value} -> {self.state}")
        self.async_update_listeners()

    async def set_timeout(self, value: int):
        self.state[SK_TIMEOUT] = int(value)
        self.run_background(self.spa.set_timeout(int(value)))
        logger.debug(f"SET TIMEOUT: {value} -> {self.state}")
        self.async_update_listeners()

    async def set_lock(self, mode: str):
        self.state[SK_LOCK] = mode
        self.run_background(self.spa.set_lock(LOCK_MODES.index(mode) + 1))
        logger.debug(f"SET LOCK: {mode} -> {self.state}")
        self.async_update_listeners()

    async def set_sanitise_time(self, time_str: str):
        self.state[SK_SANITISE_TIME] = time_str
        self.run_background(self.spa.set_sanitise_time(time_str))
        logger.debug(f"SET SANITISE TIME: {time_str} -> {self.state}")
        self.async_update_listeners()

    def run_background(self, target: Coroutine[Any, Any, Any]) -> None:
        """Run existing cloud API writes in the background, as upstream does.

        Keep the task attached to this config entry for cleanup on unload.
        """
        task_name = getattr(getattr(target, "cr_code", None), "co_name", "api_call")

        async def wrapped_target():
            try:
                return await target
            except Exception:
                logger.exception("SpaNET background command %s failed", task_name)
                self.queue_refresh()
                await self.async_request_refresh()
                raise

        self.config_entry.async_create_background_task(
            self.hass,
            wrapped_target(),
            f"SpaNET:{task_name}",
            eager_start=False,
        )

    async def _async_update_data(self):
        """Fetch data from API endpoint.

        This is the place to pre-process the data to lookup tables
        so entities can quickly look up their data.
        """
        try:
            if not self.spa:
                self.spa = await self.spanet.get_spa(self.spa_id)
            async with asyncio.timeout(10):
                await self.refresh_state()

        except SpaNetAuthFailed as exc:
            raise ConfigEntryAuthFailed("SpaNET rejected the saved login") from exc
        except SpaNetException as exc:
            raise UpdateFailed(f"Failed updating SpaNET: {exc}") from exc

    async def refresh_state(self):
        await self.scheduler.tick()
        if not self._initial_state_ready:
            # The scheduler intentionally catches individual API failures.
            # Without this guard an initial API 202 leaves state={} while
            # Home Assistant incorrectly treats config entry setup as ready.
            # UpdateFailed in the first coordinator refresh is converted by
            # Home Assistant to ConfigEntryNotReady with automatic backoff.
            missing = missing_startup_keys(
                self.state,
                heat_pump_enabled=self.config_entry.options.get(
                    OPT_ENABLE_HEAT_PUMP, False
                ),
            )
            if missing:
                raise UpdateFailed(
                    "SpaNET initial cloud snapshot incomplete "
                    f"(missing: {', '.join(missing)}); retrying setup"
                )
            self._initial_state_ready = True
        logger.debug(f"Spa {self.spa_id} Status: {self.state}")

    async def update_dashboard(self):
        dashboard_data = await self.spa.get_dashboard()
        logger.debug(f"Update Dashboard {dashboard_data}")

        self.state[SK_SETTEMP] = dashboard_data["setTemperature"]
        self.state[SK_WATERTEMP] = dashboard_data["currentTemperature"]

        status_list = []
        for s in dashboard_data["statusList"]:
            status_list.append(s.split(" ")[0])

        force_refresh = self.state.get("statusList") != status_list

        self.state["statusList"] = status_list

        # Some spa models (e.g. SVM2/SVMINI2) don't report sanitise or filtration
        # in statusList, only via the sanitiseOn boolean and statusFlags.
        status_flags = dashboard_data.get("statusFlags") or {}

        self.state[SK_HEATER] = 1 if SL_HEATING in status_list else 0
        self.state[SK_SLEEPING] = 1 if SL_SLEEPING in status_list else 0
        self.state[SK_SANITISE] = 1 if (
            dashboard_data.get("sanitiseOn")
            or status_flags.get(SF_SANITISE)
            or SL_SANITISE in status_list
        ) else 0
        self.state[SK_FILTERING] = 1 if (
            status_flags.get(SF_FILTERING) or SL_FILTERING in status_list
        ) else 0

        if force_refresh:
            for task in self.tasks[1:]:
                task.trigger()

    async def update_pumps(
        self, *, expected_mode_command: tuple[str, int] | None = None
    ):
        pump_data = await self.spa.get_pumps()
        logger.debug(f"Update Pumps {pump_data}")

        if expected_mode_command is not None:
            key, version = expected_mode_command
            # Do not overwrite a newer optimistic command with an older GET.
            if self._pump_mode_versions.get(key) != version:
                raise asyncio.CancelledError()
            # A successful HTTP response without the targeted pump is not
            # proof of anything; never 'confirm' cached optimistic state.
            entries = pump_data.get("pumpAndBlower", {}).get("pumps", [])
            if not any(str(p.get("pumpNumber")) == str(key) and
                       p.get("pumpStatus") is not None for p in entries):
                raise ValueError("Fresh pump GET did not include requested pump")

        pumps = self.state.get("pumps", {})
        for p in pump_data.get("pumpAndBlower", {}).get("pumps", []):
            pump_id = str(p["pumpNumber"])
            if not pump_id in pumps:
                pumps[pump_id] = {}
            pump = pumps.get(pump_id)
            pump["apiId"] = str(p["id"])
            pump["auto"] = bool(p.get("hasAuto", False))
            try:
                pump["speeds"] = max(1, int(p.get("pumpSpeed", 1)))
            except (TypeError, ValueError):
                pump["speeds"] = 1
            pump["canSwitchOn"] = bool(p.get("canSwitchOn"))
            # Keep the existing switch eligibility logic unchanged.
            pump["hasSwitch"] = pump["canSwitchOn"] and (
                not pump["auto"] or pump["speeds"] > 1
            )
            pump["variable_speed"] = p.get("pumpVariableSpeed")
            pump["state"] = p["pumpStatus"]

        self.state[SK_PUMPS] = pumps

        blower = pump_data.get("pumpAndBlower", {}).get("blower")
        if blower and blower.get("id") is not None:
            # blowerStatus is "off", "vari" (variable speed) or "ramp";
            # coerce a missing/null status to "off" so is_on can't read a phantom on.
            self.state[SK_BLOWER] = {
                "apiId": str(blower["id"]),
                "status": blower.get("blowerStatus") or BLOWER_STATUS_OFF,
                "speed": blower.get("blowerVariableSpeed", 0),
                "hasSwitch": blower.get("canSwitchOn", False),
            }

    async def update_information(self):
        information_data = await self.spa.get_information()
        logger.debug(f"Update Information {information_data}")

        settingsSummary = information_data.get("information", {}).get("settingsSummary", {})

        operation_mode = self.fuzzyFind(OPERATION_MODES, settingsSummary.get("operationMode"))
        self.state[SK_OPERATION_MODE] = operation_mode

        self.state[SK_POWER_SAVE] = self._lookup(
            POWER_SAVE, (settingsSummary.get("powersaveTimer") or {}).get("mode")
        )

        if self.config_entry.options.get(OPT_ENABLE_HEAT_PUMP, False):
            self.state[SK_HEAT_PUMP] = self._lookup(
                HEAT_PUMP, settingsSummary.get("heatPumpMode")
            )

            element_boost = settingsSummary.get("hpElementBoost")
            self.state[SK_ELEMENT_BOOST] = "on" if element_boost == "1" else "off"
        else:
            self.state[SK_HEAT_PUMP] = 'Off'
            self.state[SK_ELEMENT_BOOST] = "off"


        timer_data = await self.spa.get_sleep_timers()
        logger.debug(f"Update Timers {timer_data}")

        timers = {}
        for t in timer_data:
            timer_id = str(t["timerNumber"])
            if not timer_id in timers:
                timers[timer_id] = {}
            timer = timers.get(timer_id)
            timer['number'] = t["timerNumber"]
            timer["apiId"] = t["id"]
            timer["state"] = 'on' if t["isEnabled"] else 'off'
        self.state[SK_SLEEP_TIMERS] = timers

    async def update_lights(self):
        light_details = await self.spa.get_light_details()
        logger.debug(f"Update Lights {light_details}")
        self.state[SK_LIGHTS] = {
            "apiId": light_details.get('lightId'),
            "state": "on" if light_details.get('lightOn') else "off",
            "mode": light_details.get('lightMode'),
            "colour": light_details.get('lightColour'),
            "brightness": light_details.get('lightBrightness'),
            "speed": light_details.get('lightSpeed'),
        }

    async def update_filtration(self):
        data = await self.spa.get_filtration()
        logger.debug(f"Update Filtration {data}")
        self.state[SK_FILT_RUNTIME] = data.get("totalRuntime")
        interval = data.get("inBetweenCycles")
        interval = str(interval) if interval is not None else None
        # keep the select's option valid (avoids HA "not a valid option" warnings)
        self.state[SK_FILT_INTERVAL] = interval if interval in FILTRATION_INTERVAL_OPTIONS else None

    async def update_settings(self):
        data = await self.spa.get_settings_details()
        logger.debug(f"Update Settings {data}")

        timeout = data.get("timeout")
        self.state[SK_TIMEOUT] = int(timeout) if str(timeout).isdigit() else None

        # API returns e.g. "OFF"/"PARTIAL"/"FULL"; normalise to the select options.
        lock = data.get("lockMode")
        lock = lock.capitalize() if isinstance(lock, str) else None
        self.state[SK_LOCK] = lock if lock in LOCK_MODES else None

        self.state[SK_SANITISE_TIME] = data.get("sanitiseTime")

    def fuzzyFind(self, modes, mode):
        if not isinstance(mode, str) or not mode:
            return None
        for m in modes:
            if m.lower().startswith(mode.lower()):
                return m
        return None

    @staticmethod
    def _lookup(options, index):
        """Map a numeric API value to its label; None if missing or unknown."""
        try:
            return options[int(index)]
        except (TypeError, ValueError, IndexError):
            return None


