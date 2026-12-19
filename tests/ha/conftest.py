"""Home Assistant test fixtures (pytest-homeassistant-custom-component).

This directory is deliberately not a Python package, so the offline
``unittest discover`` run skips it; run it with ``pytest tests/ha``.
"""
from __future__ import annotations

import copy
import time
from types import SimpleNamespace
from unittest.mock import patch

import jwt
import pytest

from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.spanet import spanet as spanet_api
from custom_components.spanet.const import DOMAIN

SPA_ID = "4242"
EMAIL = "owner@example.com"


def make_login(expires_in: int = 3600) -> dict:
    token = jwt.encode({"exp": int(time.time()) + expires_in}, "k" * 32, algorithm="HS256")
    return {"access_token": token, "refresh_token": "refresh-fixture"}


def default_cloud() -> dict:
    """Responses shaped like the SpaNET cloud API, keyed by request path."""
    return {
        "/Devices": {"devices": [{"id": int(SPA_ID), "name": "Test Spa", "macAddress": "AA:BB:CC:DD:EE:FF"}]},
        f"/Dashboard/{SPA_ID}": {
            "setTemperature": 380,
            "currentTemperature": 365,
            "statusList": ["Heating 36.5"],
            "statusFlags": {},
        },
        f"/PumpsAndBlower/Get/{SPA_ID}": {
            "pumpAndBlower": {
                "pumps": [
                    {"id": 101, "pumpNumber": 1, "hasAuto": False, "pumpSpeed": 1, "canSwitchOn": True, "pumpStatus": "off"},
                    {"id": 109, "pumpNumber": -1, "hasAuto": True, "pumpSpeed": 1, "canSwitchOn": False, "pumpStatus": "on"},
                ],
                "blower": {"id": 55, "blowerStatus": "off", "blowerVariableSpeed": 3, "canSwitchOn": True},
            }
        },
        f"/Information/{SPA_ID}": {
            "information": {
                "settingsSummary": {
                    "operationMode": "NORM",
                    "powersaveTimer": {"mode": "1"},
                    "heatPumpMode": "0",
                    "hpElementBoost": "0",
                }
            }
        },
        f"/SleepTimers/{SPA_ID}": [{"timerNumber": 1, "id": 11, "isEnabled": True}],
        f"/Lights/GetLightDetails/{SPA_ID}": {
            "lightId": 7, "lightOn": False, "lightMode": "colour",
            "lightColour": "blue", "lightBrightness": 3, "lightSpeed": 2,
        },
        f"/Settings/Filtration/{SPA_ID}": {"totalRuntime": 4, "inBetweenCycles": 2},
        f"/Settings/GetSettingsDetails?deviceId={SPA_ID}": {"timeout": 30, "lockMode": "OFF", "sanitiseTime": "09:00"},
    }


class FakeCloud:
    """Stands in for HttpClient; records every request."""

    def __init__(self) -> None:
        self.responses = default_cloud()
        self.calls: list[tuple[str, str, object]] = []
        self.login_error: Exception | None = None
        self.login_device_ids: list[str] = []
        self.get_errors: dict[str, Exception] = {}

    def client(self, session, token_source=None):
        cloud = self

        class _Client:
            async def post(self, path, payload):
                cloud.calls.append(("POST", path, payload))
                if path == "/Login/Authenticate":
                    cloud.login_device_ids.append(payload["userDeviceId"])
                    if cloud.login_error is not None:
                        raise cloud.login_error
                    return make_login()
                if path == "/OAuth/Token":
                    return make_login()
                return ""

            async def put(self, path, payload):
                if token_source is not None:
                    await token_source.token()
                cloud.calls.append(("PUT", path, payload))
                return ""

            async def get(self, path):
                if token_source is not None:
                    await token_source.token()
                cloud.calls.append(("GET", path, None))
                if path in cloud.get_errors:
                    raise cloud.get_errors[path]
                return copy.deepcopy(cloud.responses[path])

        return _Client()

    def puts(self, fragment: str = "") -> list[tuple[str, object]]:
        return [(p, b) for m, p, b in self.calls if m == "PUT" and fragment in p]


def api_error(status: int) -> spanet_api.SpaNetApiError:
    return spanet_api.SpaNetApiError(SimpleNamespace(status=status), "")


@pytest.fixture(autouse=True)
def auto_enable_custom_integrations(enable_custom_integrations):
    """Load custom_components/spanet in every test."""
    yield


@pytest.fixture
def cloud():
    fake = FakeCloud()
    with patch.object(spanet_api, "HttpClient", side_effect=fake.client):
        yield fake


@pytest.fixture
def entry_data() -> dict:
    return {"email": EMAIL, "password": "secret", "device_id": "fixed-device-id"}


@pytest.fixture
def config_entry(hass, entry_data) -> MockConfigEntry:
    entry = MockConfigEntry(domain=DOMAIN, data=entry_data, unique_id=EMAIL, title="SpaNET")
    entry.add_to_hass(hass)
    return entry
