"""Test init of Omlet Smart Coop integration."""

from unittest.mock import AsyncMock, patch

from aiohttp import ClientError
from custom_components.omlet_smart_coop.const import DOMAIN
from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import HomeAssistant

from . import init_integration


async def test_async_setup_entry(
    hass: HomeAssistant,
    config_entry,
    mock_fetch_devices,
) -> None:
    """Test a successful setup entry."""
    await init_integration(hass, config_entry)

    assert config_entry.state is ConfigEntryState.LOADED


async def test_config_not_ready(hass: HomeAssistant, config_entry) -> None:
    """Test setup retry when the API is unavailable."""
    with patch(
        "custom_components.omlet_smart_coop.api_client.OmletApiClient.fetch_devices",
        new=AsyncMock(side_effect=ClientError("boom")),
    ):
        await init_integration(hass, config_entry)

    assert config_entry.state is ConfigEntryState.SETUP_RETRY


async def test_unload_entry(
    hass: HomeAssistant,
    config_entry,
    mock_fetch_devices,
) -> None:
    """Test successful unload of entry."""
    await init_integration(hass, config_entry)

    assert config_entry.state is ConfigEntryState.LOADED

    assert await hass.config_entries.async_unload(config_entry.entry_id)
    await hass.async_block_till_done()

    assert config_entry.state is ConfigEntryState.NOT_LOADED


async def test_upgrade_preserves_entity_ids(hass, config_entry, mock_fetch_devices):
    """Keep user entity IDs when migrating old names and remove stale duplicates."""
    from homeassistant.helpers import device_registry as dr
    from homeassistant.helpers import entity_registry as er

    config_entry.add_to_hass(hass)
    reg = er.async_get(hass)
    dev = dr.async_get(hass).async_get_or_create(
        config_entry_id=config_entry.entry_id, identifiers={(DOMAIN, "SERIAL_DOOR_1")}
    )

    def legacy(platform, uid, name, disabled=None):
        return reg.async_get_or_create(
            platform,
            DOMAIN,
            uid,
            config_entry=config_entry,
            device_id=dev.id,
            suggested_object_id=name,
            disabled_by=disabled,
        ).entity_id

    door = legacy(
        "cover", "door-1_old_coop_door", "garden", er.RegistryEntryDisabler.INTEGRATION
    )
    stale = legacy("cover", "door-1_door", "garden_2")
    light = legacy("light", "door-1_old_coop_light", "garden")
    other = legacy("sensor", "unknown_suffix", "other")
    assert await hass.config_entries.async_setup(config_entry.entry_id)
    await hass.async_block_till_done()
    assert reg.async_get(door).unique_id == "SERIAL_DOOR_1_door"
    assert reg.async_get(door).disabled_by is None
    assert reg.async_get(stale) is None
    assert reg.async_get(light).unique_id == "SERIAL_DOOR_1_light"
    assert reg.async_get(other).unique_id == "unknown_suffix"


async def test_malformed_devices(hass, config_entry, omlet_devices, mock_fetch_devices):
    """Incomplete device records must not keep healthy devices from loading."""
    omlet_devices.extend(
        [
            {},
            {
                "deviceId": "incomplete",
                "state": None,
                "configuration": [],
                "actions": {},
                "name": "",
            },
        ]
    )
    omlet_devices[0]["actions"].append(
        {
            "actionName": "restart",
            "actionValue": "restart",
            "description": "Restart",
            "url": "device/door-1/action/restart",
        }
    )
    omlet_devices[0]["state"]["door"]["lastOpenTime"] = "bad timestamp"
    await init_integration(hass, config_entry)
    assert config_entry.state is ConfigEntryState.LOADED
    assert any(s.state == "closed" for s in hass.states.async_all("cover"))


async def test_legacy_actions_without_entries(hass, caplog):
    """Actions are available even without a loaded device."""
    from homeassistant.setup import async_setup_component

    hass.services.async_register(DOMAIN, "clear_fan_time_slot", lambda call: None)
    assert await async_setup_component(hass, DOMAIN, {})
    assert not hass.services.has_service(DOMAIN, "clear_fan_time_slot")
    for service in ["show_webhook_url", "regenerate_webhook_id"]:
        await hass.services.async_call(DOMAIN, service, {}, blocking=True)
        assert "No config entries found" in caplog.text
        caplog.clear()


async def test_unloaded_entry(hass, config_entry, caplog):
    from homeassistant.setup import async_setup_component

    assert await async_setup_component(hass, DOMAIN, {})
    config_entry.add_to_hass(hass)
    hass.config_entries.async_update_entry(
        config_entry, options={"enable_webhooks": True}
    )
    await hass.services.async_call(DOMAIN, "show_webhook_url", {}, blocking=True)
    assert "no webhook_id yet" in caplog.text
    await hass.services.async_call(DOMAIN, "regenerate_webhook_id", {}, blocking=True)
    assert "coordinator is not loaded" in caplog.text
    assert config_entry.data["webhook_id"]


async def test_second_account_same_coop(hass, devices, mock_fetch_devices):
    """A shared door should not produce a second set of entities."""
    from homeassistant.helpers import entity_registry as er
    from pytest_homeassistant_custom_component.common import MockConfigEntry

    entry = MockConfigEntry(domain=DOMAIN, data={"api_key": "second"})
    await init_integration(hass, entry)
    assert entry.state is ConfigEntryState.LOADED
    assert not er.async_entries_for_config_entry(er.async_get(hass), entry.entry_id)
    assert hass.states.get(devices["cover", "SERIAL_DOOR_1_door"]).state == "closed"


async def test_migration_respects_existing_owner(
    hass, config_entry, mock_fetch_devices, caplog
):
    from homeassistant.helpers import device_registry as dr
    from homeassistant.helpers import entity_registry as er

    config_entry.add_to_hass(hass)
    reg = er.async_get(hass)
    dev = dr.async_get(hass).async_get_or_create(
        config_entry_id=config_entry.entry_id, identifiers={(DOMAIN, "SERIAL_DOOR_1")}
    )
    original = reg.async_get_or_create(
        "sensor",
        DOMAIN,
        "old_battery_level",
        config_entry=config_entry,
        device_id=dev.id,
    )
    owner = reg.async_get_or_create(
        "sensor", DOMAIN, "SERIAL_DOOR_1_battery_level", config_entry=config_entry
    )
    assert await hass.config_entries.async_setup(config_entry.entry_id)
    await hass.async_block_till_done()
    assert "already bound" in caplog.text
    assert reg.async_get(original.entity_id).unique_id == "old_battery_level"
    assert reg.async_get(owner.entity_id).unique_id == "SERIAL_DOOR_1_battery_level"


async def test_legacy_unknown_serial(
    hass, config_entry, omlet_devices, mock_fetch_devices
):
    from homeassistant.helpers import entity_registry as er

    omlet_devices[0]["deviceSerial"] = "Unknown"
    await init_integration(hass, config_entry)
    assert er.async_get(hass).async_get_entity_id("cover", DOMAIN, "door-1_door")


async def test_notification_outage(hass, config_entry, mock_fetch_devices):
    """Unavailable notifications must not prevent loading or webhook rotation."""
    with patch(
        "custom_components.omlet_smart_coop.pn.async_create",
        side_effect=RuntimeError("offline"),
    ):
        await init_integration(hass, config_entry)
        assert config_entry.state is ConfigEntryState.LOADED
        hass.config_entries.async_update_entry(
            config_entry, options={"enable_webhooks": True}
        )
        await hass.async_block_till_done()
        first = config_entry.data["webhook_id"]
        for action in ["show_webhook_url", "regenerate_webhook_id"]:
            await hass.services.async_call(DOMAIN, action, {}, blocking=True)
        await hass.async_block_till_done()
        assert first != config_entry.data["webhook_id"]
        assert await hass.config_entries.async_unload(config_entry.entry_id)
        data = dict(config_entry.data)
        data.pop("webhook_notified_id")
        hass.config_entries.async_update_entry(config_entry, data=data)
        assert await hass.config_entries.async_setup(config_entry.entry_id)
        await hass.async_block_till_done()
        assert config_entry.state is ConfigEntryState.LOADED
