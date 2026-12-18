"""Check failed first refreshes through entry setup."""

import pytest
from homeassistant.config_entries import ConfigEntryState

from . import init_integration


@pytest.mark.parametrize("payload", [None, {}, "unexpected"])
async def test_bad_payload(hass, config_entry, mock_fetch_devices, payload):
    mock_fetch_devices.return_value = payload
    await init_integration(hass, config_entry)
    assert config_entry.state is ConfigEntryState.SETUP_RETRY


@pytest.mark.parametrize(("value", "message"), [(30, "too low"), (90000, "too high")])
async def test_legacy_polling_options(
    hass, config_entry, mock_fetch_devices, caplog, value, message
):
    config_entry.add_to_hass(hass)
    hass.config_entries.async_update_entry(
        config_entry, options={"polling_interval": value}
    )
    assert await hass.config_entries.async_setup(config_entry.entry_id)
    await hass.async_block_till_done()
    assert "Polling interval " + message in caplog.text


@pytest.mark.parametrize(
    "options,seconds", [({}, 600), ({"polling_interval": 120}, 120)]
)
async def test_polling_interval(
    hass, config_entry, mock_fetch_devices, options, seconds
):
    """Use the initial choice until a later option overrides it."""
    from datetime import timedelta

    from homeassistant.util import dt as dt_util
    from pytest_homeassistant_custom_component.common import async_fire_time_changed

    config_entry.add_to_hass(hass)
    hass.config_entries.async_update_entry(
        config_entry,
        data={**config_entry.data, "polling_interval": 600},
        options=options,
    )
    assert await hass.config_entries.async_setup(config_entry.entry_id)
    await hass.async_block_till_done()
    form = await hass.config_entries.options.async_init(config_entry.entry_id)
    assert form["data_schema"]({})["polling_interval"] == seconds
    hass.config_entries.options.async_abort(form["flow_id"])
    mock_fetch_devices.reset_mock()
    now = dt_util.utcnow()
    async_fire_time_changed(hass, now + timedelta(seconds=seconds - 5))
    await hass.async_block_till_done()
    mock_fetch_devices.assert_not_awaited()
    async_fire_time_changed(hass, now + timedelta(seconds=seconds + 5))
    await hass.async_block_till_done()
    mock_fetch_devices.assert_awaited_once()
