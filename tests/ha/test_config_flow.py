"""Config flow tests run inside a real Home Assistant core."""
from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import aiohttp
import pytest

from homeassistant import config_entries
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType

from custom_components.spanet.const import DOMAIN
from custom_components.spanet.spanet import SpaNetApiError, SpaNetAuthFailed

USER_INPUT = {"email": "owner@example.com", "password": "secret"}
AUTH = "custom_components.spanet.config_flow.SpaNet.authenticate"


async def _start(hass: HomeAssistant):
    return await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_USER}
    )


async def test_user_flow_creates_entry(hass: HomeAssistant) -> None:
    result = await _start(hass)
    assert result["type"] is FlowResultType.FORM
    with patch(AUTH, AsyncMock(return_value=None)), patch(
        "custom_components.spanet.async_setup_entry", AsyncMock(return_value=True)
    ):
        result = await hass.config_entries.flow.async_configure(result["flow_id"], USER_INPUT)
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["data"]["email"] == USER_INPUT["email"]
    assert result["data"]["device_id"]
    assert result["result"].unique_id == USER_INPUT["email"]


@pytest.mark.parametrize(
    ("error", "expected"),
    [
        (SpaNetAuthFailed(), "invalid_auth"),
        (SpaNetApiError(SimpleNamespace(status=503), ""), "cannot_connect"),
        (aiohttp.ClientConnectionError(), "cannot_connect"),
        (RuntimeError("boom"), "unknown"),
    ],
)
async def test_user_flow_errors_reshow_form(hass: HomeAssistant, error, expected) -> None:
    result = await _start(hass)
    with patch(AUTH, AsyncMock(side_effect=error)):
        result = await hass.config_entries.flow.async_configure(result["flow_id"], USER_INPUT)
    # Before the fix a wrong password raised NameError here (500 in the UI).
    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {"base": expected}
