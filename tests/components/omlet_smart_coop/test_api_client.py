"""Verify the bundled client at the HTTP boundary, without network access."""

from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from aiohttp import ClientError
from custom_components.omlet_smart_coop.api_client import OmletApiClient
from custom_components.omlet_smart_coop.const import API_BASE_URL


@pytest.mark.parametrize(
    ("operation", "args", "method", "path"),
    [
        ("is_valid", (), "get", "whoami"),
        ("fetch_devices", (), "get", "device"),
        ("get_device_state", ("1",), "get", "device/1/state"),
        ("get_device_configuration", ("1",), "get", "device/1/configuration"),
        (
            "update_device_configuration",
            ("1", {"mode": "time"}),
            "put",
            "device/1/configuration",
        ),
        (
            "patch_device_configuration",
            ("1", {"mode": "time"}),
            "patch",
            "device/1/configuration",
        ),
        ("execute_action", ("/device/1/action/open",), "post", "device/1/action/open"),
    ],
)
async def test_requests(operation, args, method, path):
    client = OmletApiClient("key")
    request = getattr(client, operation)
    with patch("aiohttp.ClientSession") as session_factory:
        session = session_factory.return_value
        session.close = AsyncMock()
        send = getattr(session, method)
        response = MagicMock(status=200)
        response.json = AsyncMock(return_value={"ok": True})
        send.return_value.__aenter__.return_value = response
        result = await request(*args)
        assert result == (True if operation == "is_valid" else {"ok": True})
        session.close.assert_awaited_once()
        assert send.call_args.args == (f"{API_BASE_URL}/{path}",)
        assert send.call_args.kwargs["headers"]["Authorization"] == "Bearer key"
        if method in ("put", "patch"):
            assert send.call_args.kwargs["json"] == args[1]
        if method in ("post", "patch"):
            response.status = 204
            response.json.reset_mock()
            assert await request(*args) is None
            response.json.assert_not_awaited()
        session.close.reset_mock()
        send.side_effect = ClientError("offline")
        if operation == "is_valid":
            assert await request(*args) is False
        else:
            with pytest.raises(ClientError, match="offline"):
                await request(*args)
        session.close.assert_awaited_once()
