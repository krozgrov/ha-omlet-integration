"""Report device command failures to Home Assistant and the affected device."""

from contextlib import contextmanager
from json import JSONDecodeError

from aiohttp import ClientError, ClientResponseError, ContentTypeError
from homeassistant.exceptions import HomeAssistantError


class ActionUnavailable(Exception):
    """Omlet did not advertise the requested action."""


COMMAND_ERRORS = (
    ClientError,
    TimeoutError,
    JSONDecodeError,
    UnicodeDecodeError,
    ActionUnavailable,
)


def _failure_reason(error: Exception) -> tuple[str, str, int | None]:
    if isinstance(error, ActionUnavailable):
        return "action_unavailable", "Omlet did not offer this action.", None
    if isinstance(error, TimeoutError):
        return "timeout", "Omlet timed out. The command outcome is unknown.", None
    if isinstance(error, (ContentTypeError, JSONDecodeError, UnicodeDecodeError)):
        return "invalid_response", "Omlet returned an unreadable response.", None
    if isinstance(error, ClientResponseError) and error.status:
        status = error.status
        if status == 401:
            return (
                "authentication_error",
                "Omlet rejected the API key (HTTP 401).",
                status,
            )
        if status == 429:
            return (
                "rate_limited",
                "Omlet’s request limit was reached (HTTP 429).",
                status,
            )
        kind = "server_error" if status >= 500 else "http_error"
        return kind, f"Omlet returned HTTP {status}.", status
    return "connection_error", "Communication with Omlet failed.", None


@contextmanager
def device_command(coordinator, device_id: str, action: str):
    """Report only command errors, keeping subsequent state refreshes separate."""
    try:
        yield
    except COMMAND_ERRORS as err:
        kind, reason, status = _failure_reason(err)
        name = coordinator.data.get(device_id, {}).get("name") or device_id
        label = action.replace("_", " ").capitalize()
        message = f"{name} — {label} command failed. {reason}"
        attributes = {"action": action, "error_type": kind, "message": message}
        if status is not None:
            attributes["http_status"] = status
        for listener in tuple(coordinator.command_failure_listeners):
            listener(device_id, attributes)
        raise HomeAssistantError(message) from err
