"""Fixtures for Omlet Smart Coop tests."""

from collections.abc import Generator
from unittest.mock import AsyncMock, patch

import pytest
from custom_components.omlet_smart_coop.const import CONF_API_KEY, DOMAIN
from homeassistant.helpers import entity_registry as er
from pytest_homeassistant_custom_component.common import MockConfigEntry


@pytest.fixture
def omlet_devices() -> list[dict]:
    return [
        {
            "deviceId": "door-1",
            "deviceSerial": "SERIAL_DOOR_1",
            "firmware": "1.0.0",
            "name": "Coop Door",
            "deviceType": "Autodoor",
            "state": {
                "general": {
                    "firmwareVersionCurrent": "1.0.0",
                    "batteryLevel": 75,
                    "powerSource": "internal",
                    "uptime": 1234,
                },
                "connectivity": {
                    "wifiStrength": -45,
                    "ssid": "TestNet",
                    "connected": True,
                },
                "door": {
                    "state": "closed",
                    "lastOpenTime": "2026-01-01T08:00:00-05:00",
                    "lastCloseTime": "2026-01-01T17:00:00-05:00",
                    "fault": "none",
                    "lightLevel": 10,
                },
                "light": {"state": "off"},
            },
            "configuration": {
                "light": {
                    "mode": "auto",
                    "minutesBeforeClose": 5,
                    "maxOnTime": 3,
                    "equipped": 1,
                },
                "door": {
                    "openMode": "time",
                    "openDelay": 0,
                    "openTime": "08:00",
                    "closeMode": "time",
                    "closeDelay": 0,
                    "closeLightLevel": 6,
                    "closeTime": "17:00",
                    "openLightLevel": 15,
                },
                "fan": {},
                "connectivity": {"wifiState": "on"},
                "general": {"timezone": "America/Detroit"},
            },
            "actions": [
                {
                    "actionName": "open",
                    "description": "Open Door",
                    "actionValue": "open",
                    "url": "/device/door-1/action/open",
                },
                {
                    "actionName": "close",
                    "description": "Close Door",
                    "actionValue": "close",
                    "url": "/device/door-1/action/close",
                },
                {
                    "actionName": "on",
                    "description": "Light On",
                    "actionValue": "on",
                    "url": "/device/door-1/action/on",
                },
                {
                    "actionName": "off",
                    "description": "Light Off",
                    "actionValue": "off",
                    "url": "/device/door-1/action/off",
                },
            ],
        }
    ]


@pytest.fixture
def config_entry() -> MockConfigEntry:
    return MockConfigEntry(
        domain=DOMAIN,
        data={CONF_API_KEY: "test-api-key"},
        options={},
        title="Omlet Smart Coop",
    )


@pytest.fixture
def mock_fetch_devices(omlet_devices: list[dict]) -> Generator[AsyncMock]:
    """Mock Omlet API fetch_devices."""
    with patch(
        "custom_components.omlet_smart_coop.api_client.OmletApiClient.fetch_devices",
        new=AsyncMock(return_value=omlet_devices),
    ) as mock_fetch:
        yield mock_fetch


@pytest.fixture
async def devices(hass, config_entry, omlet_devices, mock_fetch_devices):
    """Load the three devices and resolve their actual HA entity IDs."""
    for kind, actions, settings in [
        (
            "feeder",
            ["open", "close"],
            {"mode": "time", "openTime1": "06:00", "closeTime1": "19:00"},
        ),
        (
            "fan",
            ["on", "off", "boost"],
            {
                "mode": "manual",
                "manualSpeed": 60,
                "tempOn": 25,
                "tempOff": 20,
                "tempSpeed": 80,
                "timeOn1": "08:00",
                "timeOff1": "09:00",
                **{f"timeSpeed{i}": 80 for i in range(1, 5)},
            },
        ),
    ]:
        omlet_devices.append(
            {
                "deviceId": kind + "-1",
                "deviceSerial": f"SERIAL_{kind.upper()}_1",
                "deviceType": kind,
                "name": kind.title(),
                "state": {
                    "general": {"batteryLevel": 85},
                    kind: {"state": "off" if kind == "fan" else "closed"},
                },
                "configuration": {kind: settings},
                "actions": [
                    {
                        "description": a,
                        "actionName": a,
                        "actionValue": a,
                        "url": f"/device/{kind}-1/action/{a}",
                    }
                    for a in actions
                ],
            }
        )
    config_entry.add_to_hass(hass)
    hass.config_entries.async_update_entry(
        config_entry, options={"enable_webhooks": True, "disable_polling": True}
    )
    assert await hass.config_entries.async_setup(config_entry.entry_id)
    await hass.async_block_till_done()
    return {
        (item.domain, item.unique_id): item.entity_id
        for item in er.async_entries_for_config_entry(
            er.async_get(hass), config_entry.entry_id
        )
    }


@pytest.fixture
def api():
    """Keep all command and configuration traffic local."""
    from custom_components.omlet_smart_coop.api_client import OmletApiClient

    with (
        patch.object(OmletApiClient, "execute_action") as execute,
        patch.object(OmletApiClient, "patch_device_configuration") as update,
        patch.object(
            OmletApiClient,
            "get_device_configuration",
            side_effect=lambda device_id: {"door": {"openDelay": 3}},
        ),
    ):
        yield execute, update


@pytest.fixture
def refresh(hass, config_entry, devices):
    """Deliver a webhook through HA so the next API response reaches entities."""
    from homeassistant.components.webhook import async_handle_webhook
    from homeassistant.util.aiohttp import MockRequest

    async def deliver():
        request = MockRequest(
            content=b'{"payload":{}}',
            headers={"Content-Type": "application/json"},
            method="POST",
            query_string="",
            mock_source="webhook/ws",
        )
        response = await async_handle_webhook(
            hass, config_entry.data["webhook_id"], request
        )
        assert response.status == 200
        await hass.async_block_till_done()

    return deliver
