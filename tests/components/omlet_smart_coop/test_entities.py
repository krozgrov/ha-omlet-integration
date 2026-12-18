import pytest
from custom_components.omlet_smart_coop.const import DOMAIN
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er

from . import init_integration


async def test_entity_setup_registers_device_and_entities(
    hass, config_entry, mock_fetch_devices
):
    await init_integration(hass, config_entry)

    ent_reg = er.async_get(hass)
    cover_entity_id = ent_reg.async_get_entity_id("cover", DOMAIN, "SERIAL_DOOR_1_door")
    light_entity_id = ent_reg.async_get_entity_id(
        "light", DOMAIN, "SERIAL_DOOR_1_light"
    )

    assert cover_entity_id is not None
    assert light_entity_id is not None

    dev_reg = dr.async_get(hass)
    device = dev_reg.async_get(ent_reg.async_get(cover_entity_id).device_id)
    assert (DOMAIN, "SERIAL_DOOR_1") in device.identifiers
    assert device is not None
    assert device.manufacturer == "Omlet"


async def test_sensor_states(hass, devices):
    for platform, suffix, expected in [
        ("sensor", "DOOR_1_battery_level", "75"),
        ("cover", "DOOR_1_door", "closed"),
        ("light", "DOOR_1_light", "off"),
        ("cover", "FEEDER_1_feeder", "closed"),
        ("fan", "FAN_1_fan", "off"),
    ]:
        assert hass.states.get(devices[platform, "SERIAL_" + suffix]).state == expected
    assert (
        hass.states.get(devices["sensor", "SERIAL_DOOR_1_battery_level"]).attributes[
            "state_class"
        ]
        == "measurement"
    )


@pytest.mark.parametrize(
    ("kind", "platform", "command", "action"),
    [
        ("door", "cover", "open_cover", "open"),
        ("door", "cover", "close_cover", "close"),
        ("feeder", "cover", "open_cover", "open"),
        ("feeder", "cover", "close_cover", "close"),
        ("door", "light", "turn_on", "on"),
        ("door", "light", "turn_off", "off"),
    ],
)
async def test_controls(hass, devices, api, kind, platform, command, action):
    execute, _ = api
    suffix = kind if platform == "cover" else platform
    entity = devices[platform, f"SERIAL_{kind.upper()}_1_{suffix}"]
    await hass.services.async_call(
        platform, command, {"entity_id": entity}, blocking=True
    )
    execute.assert_awaited_once_with(f"/device/{kind}-1/action/{action}")


async def test_fan_controls(hass, devices, api):
    execute, update = api

    async def control(platform, service, suffix, **data):
        await hass.services.async_call(
            platform,
            service,
            {"entity_id": devices[platform, "SERIAL_FAN_1_" + suffix], **data},
            blocking=True,
        )

    for operation, action in [
        ("turn_on", "on"),
        ("turn_off", "off"),
        ("set_preset_mode", "boost"),
    ]:
        await control(
            "fan",
            operation,
            "fan",
            **({"preset_mode": "boost"} if action == "boost" else {}),
        )
        execute.assert_awaited_with("/device/fan-1/action/" + action)
    for suffix, option, expected in [
        ("_mode", "Thermostatic", {"mode": "temperature"}),
        ("_manual_speed", "Medium", {"mode": "manual", "manualSpeed": 80}),
        ("_thermostat_speed", "Low", {"tempSpeed": 60}),
        *((f"_time_speed_{i}", "High", {f"timeSpeed{i}": 100}) for i in range(1, 5)),
    ]:
        await control("select", "select_option", "fan" + suffix, option=option)
        update.assert_awaited_with("fan-1", {"fan": expected})
    await control("time", "set_value", "timeOn1", time="10:15:00")
    update.assert_awaited_with("fan-1", {"fan": {"timeOn1": "10:15"}})
    await control("number", "set_value", "tempOn", value=26)
    update.assert_awaited_with("fan-1", {"fan": {"tempOn": 26}})
    await hass.async_block_till_done()


async def test_reprovisioned_door(hass, refresh, devices, omlet_devices, api):
    """Preserve the entity and target the new device ID after a Wi-Fi reset."""
    door = omlet_devices.pop(0)
    door["deviceId"] = "replacement"
    door["state"]["general"]["batteryLevel"] = 42
    for action in door["actions"]:
        action["url"] = action["url"].replace("door-1", "replacement")
    omlet_devices.append(door)
    battery = devices["sensor", "SERIAL_DOOR_1_battery_level"]
    await refresh()
    assert hass.states.get(battery).state == "42"
    await hass.services.async_call(
        "cover",
        "open_cover",
        {"entity_id": devices["cover", "SERIAL_DOOR_1_door"]},
        blocking=True,
    )
    api[0].assert_awaited_once_with("/device/replacement/action/open")


@pytest.mark.parametrize("mode", ["manual", "temperature"])
async def test_incomplete_fan_settings(hass, refresh, devices, omlet_devices, mode):
    fan = omlet_devices[-1]
    fan["configuration"]["fan"] = {"mode": mode, "timeOn1": "25:99", "timeOff1": "bad"}
    fan["state"]["fan"]["state"] = "boost"
    entity = devices["fan", "SERIAL_FAN_1_fan"]
    await refresh()
    assert hass.states.get(entity).attributes["preset_mode"] == "boost"
    for suffix in [
        "manual_speed",
        "thermostat_speed",
        *(f"time_speed_{n}" for n in range(1, 5)),
    ]:
        assert (
            hass.states.get(devices["select", "SERIAL_FAN_1_fan_" + suffix]).state
            == "unknown"
        )
    assert hass.states.get(devices["number", "SERIAL_FAN_1_tempOn"]).state == "unknown"
    assert hass.states.get(devices["time", "SERIAL_FAN_1_timeOn1"]).state == "unknown"


async def test_fan_override(hass, devices, refresh, omlet_devices, api):
    """Overriding an automatic schedule switches the fan to manual mode."""
    omlet_devices[-1]["configuration"]["fan"]["mode"] = "time"
    await refresh()
    entity = devices["fan", "SERIAL_FAN_1_fan"]
    await hass.services.async_call(
        "fan", "turn_off", {"entity_id": entity}, blocking=True
    )
    api[1].assert_awaited_once_with("fan-1", {"fan": {"mode": "manual"}})
    await hass.services.async_call(
        "fan", "turn_on", {"entity_id": entity, "preset_mode": "boost"}, blocking=True
    )
    api[0].assert_awaited_with("/device/fan-1/action/boost")
    await hass.async_block_till_done()


@pytest.mark.parametrize(
    ("index", "uid"), [(0, "SERIAL_DOOR_1_door"), (1, "SERIAL_FEEDER_1_feeder")]
)
async def test_removed_device(hass, devices, refresh, omlet_devices, index, uid):
    """A disappearing device must not interrupt updates from the others."""
    omlet_devices.pop(index)
    omlet_devices[-1]["state"]["general"]["batteryLevel"] = 49
    await refresh()
    assert hass.states.get(devices["cover", uid]).state == "unavailable"
    assert (
        hass.states.get(devices["sensor", "SERIAL_FAN_1_battery_level"]).state == "49"
    )
