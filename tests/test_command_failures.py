"""Command failures through the entity and service entry points."""

import asyncio
from pathlib import Path
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock, MagicMock, Mock, patch

from aiohttp import ClientConnectionError, ClientResponseError
from homeassistant.exceptions import HomeAssistantError

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from custom_components.omlet_smart_coop import event, services
from custom_components.omlet_smart_coop.api_client import OmletApiClient
from custom_components.omlet_smart_coop.const import DOMAIN
from custom_components.omlet_smart_coop.cover import OmletDoorCover, OmletFeederCover
from custom_components.omlet_smart_coop.fan import OmletFan
from custom_components.omlet_smart_coop.light import OmletLight


def http_error(status):
    return ClientResponseError(
        SimpleNamespace(real_url="https://example.invalid/private"),
        (),
        status=status,
        message="private response",
    )


class CommandFailureTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.client = OmletApiClient("dummy")
        self.client._session = MagicMock()
        self.response = MagicMock(status=204)
        self.client._session.post.return_value.__aenter__.return_value = self.response
        self.coord = SimpleNamespace(
            data={
                "one": {
                    "name": "Hen house",
                    "deviceSerial": "serial",
                    "actions": [
                        {"actionValue": action, "url": f"device/one/action/{action}"}
                        for action in ("open", "close", "on")
                    ],
                },
                "two": {"name": "Other"},
            },
            api_client=self.client,
            command_failure_listeners=set(),
            async_request_refresh=AsyncMock(),
            async_add_listener=Mock(return_value=Mock()),
            last_update_success=False,
        )
        self.door = OmletDoorCover(self.coord, "one", "Hen house")
        self.handlers = {}
        hass = SimpleNamespace(
            data={DOMAIN: {"entry": {"coordinator": self.coord}}},
            services=SimpleNamespace(
                async_services=lambda: {},
                has_service=lambda domain, service: False,
                async_register=lambda domain, service, handler: self.handlers.update(
                    {service: handler}
                ),
            ),
        )
        await services.async_register_services(hass)
        entities = []
        with patch.object(event, "should_add_entity", return_value=True):
            await event.async_setup_entry(
                hass, SimpleNamespace(entry_id="entry"), entities.extend
            )
        self.failed, self.other = entities
        for entity in entities:
            entity.async_write_ha_state = Mock()
            await entity.async_added_to_hass()
            self.addCleanup(entity._call_on_remove_callbacks)

    async def test_open_http_500_repeats_for_only_the_affected_device(self):
        self.response.raise_for_status.side_effect = http_error(500)
        self.assertEqual(self.failed.unique_id, "serial_command_failed")
        self.assertTrue(self.failed.available)
        for count in (1, 2):
            with self.assertRaisesRegex(
                HomeAssistantError, "Hen house.*HTTP 500"
            ) as ctx:
                await self.door.async_open_cover()
            self.assertEqual(self.failed.async_write_ha_state.call_count, count)
            self.assertNotIn("private", str(ctx.exception))
            self.assertEqual(
                self.failed.state_attributes,
                {
                    "event_type": "command_failed",
                    "action": "open",
                    "error_type": "server_error",
                    "http_status": 500,
                    "message": str(ctx.exception),
                },
            )
            self.assertIsNotNone(self.failed.state)
        self.assertEqual(self.client._session.post.call_count, 2)
        self.other.async_write_ha_state.assert_not_called()
        self.coord.async_request_refresh.assert_not_awaited()

    async def test_success_and_refresh_error_do_not_emit(self):
        await self.door.async_close_cover()
        self.coord.async_request_refresh.assert_awaited_once()
        self.coord.async_request_refresh.side_effect = TimeoutError
        with self.assertRaises(TimeoutError):
            await self.door.async_open_cover()
        self.failed.async_write_ha_state.assert_not_called()

    async def test_error_categories_and_missing_actions(self):
        feeder = OmletFeederCover(self.coord, "one", "Hen house")
        light = OmletLight(self.coord, "one", "Hen house")
        for method, error, kind in (
            (feeder.async_close_cover, http_error(401), "authentication_error"),
            (light.async_turn_on, http_error(429), "rate_limited"),
            (
                self.door.async_open_cover,
                ClientConnectionError("private"),
                "connection_error",
            ),
            (self.door.async_close_cover, TimeoutError(), "timeout"),
            (light.async_turn_off, None, "action_unavailable"),
        ):
            self.client.execute_action = AsyncMock(side_effect=error)
            with self.assertRaises(HomeAssistantError):
                await method()
            self.assertEqual(self.failed.state_attributes["error_type"], kind)
            if not isinstance(error, ClientResponseError):
                self.assertNotIn("http_status", self.failed.state_attributes)

    async def test_unload_and_cancellation(self):
        self.client.execute_action = AsyncMock(side_effect=asyncio.CancelledError)
        with self.assertRaises(asyncio.CancelledError):
            await self.door.async_open_cover()
        self.failed._call_on_remove_callbacks()
        self.client.execute_action.side_effect = TimeoutError
        with self.assertRaises(HomeAssistantError):
            await self.door.async_open_cover()
        self.failed.async_write_ha_state.assert_not_called()

    async def test_fan_manual_mode_and_action_failures_report_once(self):
        self.coord.data["one"]["configuration"] = {"fan": {"mode": "time"}}
        fan = OmletFan(self.coord, "one", "Hen house")
        self.client.patch_device_configuration = AsyncMock(side_effect=TimeoutError)
        self.client.execute_action = AsyncMock(side_effect=http_error(500))
        with self.assertRaisesRegex(HomeAssistantError, "HTTP 500"):
            await fan.async_turn_off()
        self.client.execute_action.assert_awaited_once()
        self.failed.async_write_ha_state.assert_called_once()
        self.assertEqual(self.failed.state_attributes["action"], "turn_fan_off")

    async def test_multi_target_services(self):
        for service, data, method in (
            ("open_door", {}, "execute_action"),
            ("close_door", {}, "execute_action"),
            ("restart_device", {}, "execute_action"),
            (
                "update_feeder_schedule",
                {"open_time": "07:00"},
                "patch_device_configuration",
            ),
            (
                "update_door_schedule",
                {"door_mode": "manual"},
                "get_device_configuration",
            ),
            ("update_overnight_sleep", {}, "patch_device_configuration"),
            ("set_fan_mode", {"mode": "manual"}, "patch_device_configuration"),
            ("turn_fan_on", {}, "patch_device_configuration"),
        ):
            with self.subTest(service=service):
                self.failed.async_write_ha_state.reset_mock()
                self.client.execute_action = AsyncMock()
                self.client.patch_device_configuration = AsyncMock()
                request = AsyncMock(side_effect=[http_error(500), {}])
                setattr(self.client, method, request)
                call = SimpleNamespace(service=service, data=data)
                with (
                    patch.object(
                        services,
                        "_resolve_targets",
                        AsyncMock(return_value=[(self.coord, ["one", "two"])]),
                    ),
                    patch.object(services, "schedule_followup_refresh"),
                    self.assertRaisesRegex(HomeAssistantError, "HTTP 500"),
                ):
                    await self.handlers[service](call)
                self.assertEqual(request.await_count, 2)
                self.failed.async_write_ha_state.assert_called_once()
                self.other.async_write_ha_state.assert_not_called()
                if service == "turn_fan_on":
                    self.assertEqual(self.client.execute_action.await_count, 2)
