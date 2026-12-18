"""Exercise registered actions and HA device and entity targeting."""

from datetime import time

import pytest
from custom_components.omlet_smart_coop.const import DOMAIN
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError
from homeassistant.helpers import entity_registry as er


@pytest.fixture
def invoke(hass, devices):
    async def call(service, **data):
        await hass.services.async_call(DOMAIN, service, data, blocking=True)

    return call


async def test_commands(hass, invoke, devices, api):
    execute, _ = api
    door = er.async_get(hass).async_get(devices["cover", "SERIAL_DOOR_1_door"])
    await invoke("open_door", device_id=door.device_id)
    execute.assert_awaited_with("device/door-1/action/open")
    await invoke("close_door", entity_id=devices["cover", "SERIAL_DOOR_1_door"])
    execute.assert_awaited_with("device/door-1/action/close")
    await invoke("restart_device", name="Coop Door")
    assert execute.await_args.args[0].endswith("device/door-1/action/restart")
    with pytest.raises(ServiceValidationError):
        await invoke("open_door", name="Missing")
    execute.side_effect = TimeoutError
    with pytest.raises(HomeAssistantError, match="timed out"):
        await invoke("open_door", device_id=door.device_id)
    event = hass.states.get(devices["event", "SERIAL_DOOR_1_command_failed"])
    assert event.attributes["error_type"] == "timeout"


async def test_schedules(invoke, api):
    _, update = api
    for start, end in [("6:5", "21:30:00"), (time(6, 5), time(21, 30))]:
        await invoke(
            "update_door_schedule",
            name="Coop Door",
            door_mode="time",
            open_time=start,
            close_time=end,
        )
        update.assert_awaited_with(
            "door-1",
            {
                "door": {
                    "openDelay": 3,
                    "openMode": "time",
                    "closeMode": "time",
                    "openTime": "06:05",
                    "closeTime": "21:30",
                }
            },
        )
    await invoke(
        "update_door_schedule", name="Coop Door", door_mode="light", close_light_level=7
    )
    update.assert_awaited_with(
        "door-1",
        {
            "door": {
                "openDelay": 3,
                "openMode": "light",
                "closeMode": "light",
                "closeLightLevel": 7,
            }
        },
    )
    with pytest.raises(ServiceValidationError):
        await invoke("update_door_schedule", name="Coop Door", door_mode="bad")
    await invoke(
        "update_feeder_schedule",
        name="Feeder",
        feeder_mode="time",
        time_slot=3,
        open_time="07:15",
        close_time="08:45",
    )
    update.assert_awaited_with(
        "feeder-1",
        {"feeder": {"mode": "time", "openTime3": "07:15", "closeTime3": "08:45"}},
    )


async def test_sleep(invoke, api):
    _, update = api
    for mode, interval in [
        ("power_savings", 600),
        ("responsive", 120),
        ("notifications_only", 86400),
        ("unknown", 600),
    ]:
        await invoke(
            "update_overnight_sleep",
            name="Coop Door",
            poll_mode=mode,
            start_time=time(22, 10) if interval == 120 else "22:10",
            end_time=time(5, 5) if interval == 120 else "5:5",
        )
        data = update.await_args.args[1]["general"]
        assert (
            data["pollFreq"],
            data["overnightSleepStart"],
            data["overnightSleepEnd"],
        ) == (interval, "22:10", "05:05")


async def test_fan_settings(hass, invoke, api):
    execute, update = api
    for action in ["on", "off"]:
        await invoke("turn_fan_" + action, name="Fan")
        assert execute.await_args.args[0].endswith("fan-1/action/" + action)
    for data, expected in [
        (
            {"mode": "manual", "manual_speed": "low"},
            {"mode": "manual", "manualSpeed": 60},
        ),
        (
            {
                "mode": "time",
                "slot": 3,
                "on_time": "06:15",
                "off_time": time(8, 30),
                "time_speed": "high",
            },
            {
                "mode": "time",
                "timeOn3": "06:15",
                "timeOff3": "08:30",
                "timeSpeed3": 100,
            },
        ),
        (
            {"mode": "time", "clear_slot": 4},
            {
                "mode": "time",
                "timeOn4": "00:00",
                "timeOff4": "00:00",
                "timeSpeed4": 100,
            },
        ),
        (
            {
                "mode": "thermostatic",
                "temp_on": 25,
                "temp_off": 20,
                "thermostatic_speed": "medium",
            },
            {"mode": "temperature", "tempOn": 25, "tempOff": 20, "tempSpeed": 80},
        ),
    ]:
        await invoke("set_fan_mode", name="Fan", **data)
        update.assert_awaited_with("fan-1", {"fan": expected})
    await hass.async_block_till_done()


async def test_invalid_fan_settings(invoke, api):
    for data in [
        {"mode": "bad"},
        {"mode": "manual", "manual_speed": "bad"},
        {"mode": "temperature", "thermostatic_speed": "bad"},
        {"clear_slot": 2, "on_time": "08:00"},
        {"time_speed": "bad"},
        *({"clear_slot": s} for s in ("bad", 5)),
        *({"on_time": "08:00", "time_slot": s} for s in ("bad", 0)),
    ]:
        with pytest.raises(ServiceValidationError):
            await invoke("set_fan_mode", **{"mode": "time", "name": "Fan", **data})
    api[1].assert_not_awaited()


async def test_fan_cycle(hass, refresh, invoke, api, omlet_devices, devices):
    from unittest.mock import call

    omlet_devices[-1]["state"]["fan"]["state"] = "on"
    await refresh()
    await invoke(
        "set_fan_mode",
        name="Fan",
        mode="time",
        clear_time_slot=True,
        slot=1,
        apply_immediately=True,
    )
    api[1].assert_awaited_with(
        "fan-1",
        {
            "fan": {
                "mode": "time",
                "timeOn2": "00:00",
                "timeOff2": "00:00",
                "timeSpeed2": 100,
            }
        },
    )
    assert api[0].await_args_list == [
        call("device/fan-1/action/off"),
        call("device/fan-1/action/on"),
    ]
    await hass.async_block_till_done()


async def test_clear_default_slot(hass, invoke, api):
    await invoke(
        "set_fan_mode",
        name="Fan",
        mode="time",
        clear_time_slot=True,
        apply_immediately=False,
    )
    api[1].assert_awaited_once_with(
        "fan-1",
        {
            "fan": {
                "mode": "time",
                "timeOn2": "00:00",
                "timeOff2": "00:00",
                "timeSpeed2": 100,
            }
        },
    )
    await hass.async_block_till_done()


async def test_invalid_response(invoke, api):
    from json import JSONDecodeError

    api[0].side_effect = JSONDecodeError("invalid", "", 0)
    with pytest.raises(HomeAssistantError, match="unreadable"):
        await invoke("open_door", name="Coop Door")
