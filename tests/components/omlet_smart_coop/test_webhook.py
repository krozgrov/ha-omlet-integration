"""Dispatch requests through HA without binding an HTTP port."""

import pytest
from homeassistant.components.webhook import async_handle_webhook
from homeassistant.util.aiohttp import MockRequest


@pytest.mark.parametrize("token", [None, "wrong", "secret"])
async def test_webhook(hass, config_entry, mock_fetch_devices, token):
    config_entry.add_to_hass(hass)
    hass.config_entries.async_update_entry(
        config_entry, options={"enable_webhooks": True, "webhook_token": "secret"}
    )
    assert await hass.config_entries.async_setup(config_entry.entry_id)
    await hass.async_block_till_done()
    headers = {"Content-Type": "application/json"}
    if token:
        headers["X-Omlet-Token"] = token
    request = MockRequest(
        content=b'{"payload":{"deviceId":"door-1"}}',
        headers=headers,
        method="POST",
        query_string="",
        mock_source="webhook/ws",
    )
    mock_fetch_devices.reset_mock()
    response = await async_handle_webhook(
        hass, config_entry.data["webhook_id"], request
    )
    assert response.status == 200
    assert not response.body
    await hass.async_block_till_done()
    assert mock_fetch_devices.await_count == int(token == "secret")


async def test_webhook_lifecycle(hass, config_entry, mock_fetch_devices):
    """Options and rotation must replace the active webhook without a restart."""
    from custom_components.omlet_smart_coop.const import DOMAIN
    from homeassistant.components.webhook import async_register, async_unregister

    from . import init_integration

    await init_integration(hass, config_entry)

    async def service(action):
        await hass.services.async_call(DOMAIN, action, {}, blocking=True)
        await hass.async_block_till_done()

    async def enable(value):
        hass.config_entries.async_update_entry(
            config_entry, options={"disable_polling": value, "enable_webhooks": value}
        )
        await hass.async_block_till_done()

    def registered(hook):
        # HA rejects a second handler on the same ID.
        try:
            async_register(hass, DOMAIN, "probe", hook, async_handle_webhook)
        except ValueError:
            return True
        async_unregister(hass, hook)
        return False

    await service("show_webhook_url")
    await enable(True)
    first = config_entry.data["webhook_id"]
    assert registered(first)
    await service("show_webhook_url")
    await service("regenerate_webhook_id")
    second = config_entry.data["webhook_id"]
    assert first != second
    assert not registered(first)
    assert registered(second)
    await enable(False)
    assert not registered(second)
    await service("regenerate_webhook_id")
    assert not registered(config_entry.data["webhook_id"])


async def test_legacy_id(hass, config_entry, mock_fetch_devices):
    from custom_components.omlet_smart_coop.const import DOMAIN

    config_entry.add_to_hass(hass)
    hass.config_entries.async_update_entry(
        config_entry,
        data={**config_entry.data, "webhook_id": DOMAIN},
        options={"enable_webhooks": True},
    )
    assert await hass.config_entries.async_setup(config_entry.entry_id)
    await hass.async_block_till_done()
    assert config_entry.data["webhook_id"] != DOMAIN
    assert len(config_entry.data["webhook_id"]) == 32
    assert await hass.config_entries.async_unload(config_entry.entry_id)


@pytest.mark.parametrize(
    ("url", "warning"),
    [
        ("", "No webhook"),
        ("example.org/path", "missing"),
        ("https://localhost/path", "localhost"),
        ("https://127.0.0.1/path", "loopback"),
        ("https://8.8.8.8/path", None),
    ],
)
def test_url_hints(url, warning):
    from custom_components.omlet_smart_coop.webhook_helpers import (
        WebhookUrlInfo,
        describe_webhook_url,
    )

    info = WebhookUrlInfo(url=url, warning=describe_webhook_url(url))
    assert info.is_publicly_reachable == (warning is None)
    if warning:
        assert warning in info.warning


async def test_request_without_coordinator(hass, config_entry, caplog):
    from custom_components.omlet_smart_coop.webhook_helpers import (
        create_omlet_webhook_handler,
    )

    handler = create_omlet_webhook_handler(config_entry, None)
    request = MockRequest(
        content=b"{}",
        headers={},
        method="POST",
        query_string="",
        mock_source="webhook/ws",
    )
    assert (await handler(hass, "hook", request)).status == 200
    assert "no coordinator" in caplog.text


def test_payload_helpers():
    from types import SimpleNamespace

    from custom_components.omlet_smart_coop import webhook_helpers as hooks

    assert hooks.get_webhook_payload_shape(None) == "non-json-or-empty"
    assert hooks.get_webhook_payload_shape([]) == "list"
    assert hooks.extract_webhook_event([]) == {}
    assert hooks.webhook_id_suffix(None) == "missing"
    request = SimpleNamespace(headers=None, query={"token": "fallback"})
    assert hooks.get_provided_webhook_token(request, {}) == "fallback"


async def test_webhook_shutdown(config_entry, caplog):
    """Do not leak a coroutine or request a retry if scheduling fails."""
    from types import SimpleNamespace
    from unittest.mock import AsyncMock, Mock

    from custom_components.omlet_smart_coop.webhook_helpers import (
        create_omlet_webhook_handler,
    )

    scheduler = SimpleNamespace(
        async_create_task=Mock(side_effect=RuntimeError("shutdown"))
    )
    refresh = AsyncMock()
    handler = create_omlet_webhook_handler(
        config_entry, SimpleNamespace(async_request_refresh=refresh)
    )
    request = SimpleNamespace(json=AsyncMock(return_value={}))
    assert (await handler(scheduler, "hook", request)).status == 200
    assert "Failed to schedule" in caplog.text
    refresh.assert_not_awaited()


async def test_invalid_token_data(caplog):
    from types import SimpleNamespace
    from unittest.mock import AsyncMock

    from custom_components.omlet_smart_coop.webhook_helpers import (
        create_omlet_webhook_handler,
    )

    class InvalidToken:
        def __str__(self):
            raise ValueError("bad token")

    handler = create_omlet_webhook_handler(
        SimpleNamespace(options={"token": InvalidToken()}), None
    )
    request = SimpleNamespace(json=AsyncMock(return_value={}))
    assert (await handler(None, "hook", request)).status == 200
    assert "Error validating" in caplog.text
