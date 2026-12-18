"""Exercise setup, retries and options through Home Assistant."""

from hashlib import sha256
from unittest.mock import patch

import pytest
from custom_components.omlet_smart_coop.const import DOMAIN
from homeassistant.config_entries import SOURCE_USER, ConfigEntryState
from homeassistant.data_entry_flow import FlowResultType, InvalidData

KEY = "test-api-key"
UNIQUE_ID = sha256(KEY.encode()).hexdigest()


@pytest.mark.parametrize("error", [None, "invalid_auth", "unknown"])
async def test_setup(hass, mock_fetch_devices, error):
    """A user can recover from either error without starting a new flow."""
    flow = hass.config_entries.flow
    result = await flow.async_init(DOMAIN, context={"source": SOURCE_USER})
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "user"
    with patch(
        "custom_components.omlet_smart_coop.config_flow.OmletApiClient.is_valid"
    ) as valid:
        valid.return_value = True
        if error:
            valid.side_effect = [
                False if error == "invalid_auth" else TimeoutError(),
                True,
            ]
            result = await flow.async_configure(result["flow_id"], {"api_key": "bad"})
            assert result["type"] is FlowResultType.FORM
            assert result["errors"] == {
                "api_key" if error == "invalid_auth" else "base": error
            }
        data = {"api_key": KEY, "polling_interval": 600}
        result = await flow.async_configure(result["flow_id"], data)
        await hass.async_block_till_done()
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["data"] == data
    assert result["result"].unique_id == UNIQUE_ID
    assert result["result"].state is ConfigEntryState.LOADED


async def test_duplicate_key(hass, config_entry):
    config_entry.add_to_hass(hass)
    hass.config_entries.async_update_entry(config_entry, unique_id=UNIQUE_ID)
    with patch(
        "custom_components.omlet_smart_coop.config_flow.OmletApiClient.is_valid",
        return_value=True,
    ):
        result = await hass.config_entries.flow.async_init(
            DOMAIN, context={"source": SOURCE_USER}, data={"api_key": KEY}
        )
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "already_configured"
    assert hass.config_entries.async_entries(DOMAIN) == [config_entry]


@pytest.mark.parametrize(("invalid", "valid"), [(59, 60), (86401, 86400)])
async def test_options(hass, config_entry, invalid, valid):
    config_entry.add_to_hass(hass)
    flow = hass.config_entries.options
    result = await flow.async_init(config_entry.entry_id)
    assert result["type"] is FlowResultType.FORM
    with pytest.raises(InvalidData):
        await flow.async_configure(result["flow_id"], {"polling_interval": invalid})
    options = {
        "polling_interval": valid,
        "enable_webhooks": True,
        "webhook_token": "token",
        "disable_polling": False,
    }
    result = await flow.async_configure(result["flow_id"], options)
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert config_entry.options == options
