"""Test diagnostics for Omlet Smart Coop integration."""

from unittest.mock import AsyncMock, patch

from custom_components.omlet_smart_coop.const import (
    CONF_API_KEY,
    CONF_WEBHOOK_TOKEN,
    DOMAIN,
)
from custom_components.omlet_smart_coop.diagnostics import (
    async_get_config_entry_diagnostics,
)
from homeassistant.components.diagnostics import REDACTED
from homeassistant.core import HomeAssistant
from pytest_homeassistant_custom_component.common import MockConfigEntry

from . import init_integration


async def test_entry_diagnostics_redacts_secrets(
    hass: HomeAssistant,
    omlet_devices,
) -> None:
    """Ensure diagnostics redact secrets."""
    entry = MockConfigEntry(
        domain=DOMAIN,
        data={CONF_API_KEY: "test-api-key"},
        options={CONF_WEBHOOK_TOKEN: "secret"},
        title="Omlet Smart Coop",
    )

    with patch(
        "custom_components.omlet_smart_coop.api_client.OmletApiClient.fetch_devices",
        new=AsyncMock(return_value=omlet_devices),
    ):
        await init_integration(hass, entry)

    diagnostics = await async_get_config_entry_diagnostics(hass, entry)

    assert diagnostics["entry"]["data"][CONF_API_KEY] == REDACTED
    assert diagnostics["entry"]["options"][CONF_WEBHOOK_TOKEN] == REDACTED


async def test_device_diagnostics(hass, devices, config_entry):
    from custom_components.omlet_smart_coop.diagnostics import (
        async_get_device_diagnostics,
    )
    from homeassistant.helpers import device_registry as dr

    device = next(
        item
        for item in dr.async_entries_for_config_entry(
            dr.async_get(hass), config_entry.entry_id
        )
        if (DOMAIN, "SERIAL_DOOR_1") in item.identifiers
    )
    # Older registry entries may only know the serial, not the current device ID.
    device = dr.async_get(hass).async_update_device(
        device.id, new_identifiers={(DOMAIN, "SERIAL_DOOR_1")}
    )
    result = await async_get_device_diagnostics(hass, config_entry, device)
    assert result["device"]["id"] == device.id
    assert result["device_data"]["state"]["general"]["batteryLevel"] == 75
    assert "test-api-key" not in str(result)
