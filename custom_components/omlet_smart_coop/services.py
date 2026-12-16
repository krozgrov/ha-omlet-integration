"""Services for the Omlet Smart Coop integration."""

from __future__ import annotations
import logging
import inspect
from typing import Any
import voluptuous as vol

from homeassistant.core import HomeAssistant, ServiceCall
from homeassistant.const import UnitOfTemperature
from homeassistant.components import persistent_notification as pn
from homeassistant.helpers.device_registry import async_get as async_get_device_registry
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError
from homeassistant.helpers import config_validation as cv, entity_registry as er
from homeassistant.helpers.service import async_extract_entity_ids
from homeassistant.util.unit_conversion import TemperatureConverter

from .commands import device_command
from .coordinator import OmletDataCoordinator
from .fan_helpers import FAN_SPEED_MAP, apply_fan_settings, schedule_followup_refresh, send_fan_action
from .webhook_helpers import (
    build_webhook_url_info,
    format_webhook_url_message,
    register_omlet_webhook,
    rotate_omlet_webhook_id,
)
from .const import (
    DOMAIN,
    SERVICE_OPEN_DOOR,
    SERVICE_CLOSE_DOOR,
    SERVICE_RESTART_DEVICE,
    SERVICE_UPDATE_OVERNIGHT_SLEEP,
    SERVICE_UPDATE_DOOR_SCHEDULE,
    SERVICE_UPDATE_FEEDER_SCHEDULE,
    SERVICE_SHOW_WEBHOOK_URL,
    CONF_WEBHOOK_ID,
    CONF_ENABLE_WEBHOOKS,
    CONF_WEBHOOK_NOTIFIED_ID,
    ATTR_ENABLED,
    ATTR_START_TIME,
    ATTR_END_TIME,
    ATTR_OPEN_TIME,
    ATTR_CLOSE_TIME,
    VALID_DOOR_MODES,
    ATTR_DOOR_MODE,
    ATTR_FEEDER_MODE,
    ATTR_TIME_SLOT,
    ATTR_OPEN_LIGHT_LEVEL,
    ATTR_CLOSE_LIGHT_LEVEL,
    ATTR_POLL_MODE,
    POLL_MODE_RESPONSIVE,
    POLL_MODE_POWER_SAVINGS,
    POLL_MODE_NOTIFICATIONS_ONLY,
    POLL_FREQ_RESPONSIVE,
    POLL_FREQ_POWER_SAVINGS,
    POLL_FREQ_NOTIFICATIONS_ONLY,
)

_LOGGER = logging.getLogger(__name__)

def _bool_with_default(value: Any, default: bool) -> bool:
    """Return bool(value) but treat None as 'use default'."""
    if value is None:
        return bool(default)
    return bool(value)


def _fmt_time_hhmm(value: Any) -> str | None:
    """Normalize HA time selector value into HH:MM string."""
    if value is None:
        return None
    if isinstance(value, str):
        parts = value.split(":")
        if len(parts) >= 2:
            return f"{parts[0]:0>2}:{parts[1]:0>2}"
        return None
    # datetime.time-like
    try:
        return value.strftime("%H:%M")
    except Exception:
        return None


def _feeder_schedule_patch(data: dict[str, Any]) -> dict[str, Any]:
    """Validate all supplied feeder settings before changing any device."""
    def integer_in_range(field: str, minimum: int, maximum: int) -> int:
        value = data.get(field, 1)
        try:
            number = int(value)
            if isinstance(value, bool) or float(value) != number:
                raise ValueError
        except (TypeError, ValueError, OverflowError) as err:
            raise ServiceValidationError(
                f"{field} must be an integer between {minimum} and {maximum}"
            ) from err
        if not minimum <= number <= maximum:
            raise ServiceValidationError(
                f"{field} must be between {minimum} and {maximum}"
            )
        return number

    slot = integer_in_range(ATTR_TIME_SLOT, 1, 4)
    patch: dict[str, Any] = {}
    if ATTR_FEEDER_MODE in data:
        mode = data[ATTR_FEEDER_MODE]
        if mode not in VALID_DOOR_MODES:
            raise ServiceValidationError(
                f"Invalid feeder mode '{mode}'. Valid: {', '.join(VALID_DOOR_MODES)}"
            )
        patch["mode"] = mode
    for attr, key in (
        (ATTR_OPEN_TIME, f"openTime{slot}"),
        (ATTR_CLOSE_TIME, f"closeTime{slot}"),
    ):
        if attr in data:
            try:
                patch[key] = cv.time(data[attr]).strftime("%H:%M")
            except vol.Invalid as err:
                raise ServiceValidationError(f"Invalid {attr}: {data[attr]}") from err
    for attr, key in (
        (ATTR_OPEN_LIGHT_LEVEL, "openLightLevel"),
        (ATTR_CLOSE_LIGHT_LEVEL, "closeLightLevel"),
    ):
        if attr in data:
            patch[key] = integer_in_range(attr, 1, 99)
    if not patch:
        raise ServiceValidationError("Nothing to update")
    return patch


def _iter_coordinators(hass: HomeAssistant) -> list[OmletDataCoordinator]:
    """Return active coordinators for this integration."""
    out: list[OmletDataCoordinator] = []
    domain_bucket = hass.data.get(DOMAIN, {}) or {}
    for entry_bucket in domain_bucket.values():
        if isinstance(entry_bucket, dict):
            coord = entry_bucket.get("coordinator")
            if isinstance(coord, OmletDataCoordinator):
                out.append(coord)
    return out


async def _resolve_targets(
    hass: HomeAssistant, call: ServiceCall
) -> list[tuple[OmletDataCoordinator, list[str]]]:
    """Resolve the service call target into (coordinator, [device_ids]) pairs."""
    results: list[tuple[OmletDataCoordinator, list[str]]] = []
    for coord in _iter_coordinators(hass):
        ids = await get_integration_device_ids(hass, coord, call, log_errors=False)
        if ids:
            results.append((coord, ids))
    if not results:
        _LOGGER.error("No matching Omlet devices found. Service call data: %s", call.data)
    return results


async def get_integration_device_ids(
    hass: HomeAssistant,
    coordinator: OmletDataCoordinator,
    call: ServiceCall,
    *,
    log_errors: bool = True,
) -> list[str]:
    """Map Home Assistant device identifiers to integration device IDs."""
    # Read from call data (HA injects target refs into device_id/entity_id)
    call_data = call.data
    device_ids = call_data.get("device_id", [])
    device_name = call_data.get("name")

    _LOGGER.debug("Full service call data: %s", call_data)

    # Ensure device_ids is a list
    if not isinstance(device_ids, list):
        device_ids = [device_ids] if device_ids else []

    # Resolve entity_ids from targets (supports device/area/label selection).
    # HA 2026.10 removes the hass argument; keep compatibility with older cores.
    try:
        try:
            resolved = async_extract_entity_ids(call)
        except TypeError:
            resolved = async_extract_entity_ids(hass, call)
        if inspect.isawaitable(resolved):
            resolved = await resolved
        entity_ids = list(resolved)
    except Exception as err:
        _LOGGER.debug("Failed to resolve entity_ids from service target: %s", err)
        entity_ids = []

    _LOGGER.debug("Processing device IDs: %s", device_ids)

    # Map Home Assistant device_ids to integration-specific device_ids
    integration_device_ids = []  # Changed to list
    device_registry = async_get_device_registry(hass)

    # Process all device IDs
    for device_id in device_ids:
        ha_device = device_registry.async_get(device_id)
        if ha_device:
            identifiers = [value for domain, value in ha_device.identifiers if domain == DOMAIN]
            _LOGGER.debug("Found Omlet identifiers: %s", identifiers)

            # Look up the device ID using serial or deviceId identifiers
            for identifier in identifiers:
                for dev_id, dev_data in coordinator.devices.items():
                    if dev_data.get("deviceSerial") == identifier or dev_data.get("deviceId") == identifier:
                        if dev_id not in integration_device_ids:
                            integration_device_ids.append(dev_id)
                            _LOGGER.debug(
                                "Mapped identifier %s to device ID: %s",
                                identifier,
                                dev_id,
                            )
                        break

    # If no IDs found yet, try entity_id(s)
    if not integration_device_ids and entity_ids:
        ent_reg = er.async_get(hass)
        for ent_id in entity_ids:
            try:
                ent_entry = ent_reg.async_get(ent_id)
                if ent_entry and ent_entry.device_id:
                    ha_device = device_registry.async_get(ent_entry.device_id)
                    if ha_device:
                        identifiers = [
                            value for domain, value in ha_device.identifiers if domain == DOMAIN
                        ]
                        for identifier in identifiers:
                            for dev_id, dev_data in coordinator.devices.items():
                                if dev_data.get("deviceSerial") == identifier or dev_data.get("deviceId") == identifier:
                                    if dev_id not in integration_device_ids:
                                        integration_device_ids.append(dev_id)
                                    break
            except Exception as e:
                _LOGGER.debug("Failed entity_id resolution via registry for %s: %s", ent_id, e)

    # If still no IDs, try device name
    if not integration_device_ids and device_name:
        for dev_id, dev_data in coordinator.devices.items():
            if dev_data.get("name") == device_name:
                integration_device_ids.append(dev_id)
                break

    # Validate the resolved device_ids
    if not integration_device_ids:
        if log_errors:
            _LOGGER.error("No valid device IDs found. Service call data: %s", call_data)
        else:
            _LOGGER.debug("No valid device IDs found for this coordinator")
        return []

    # Verify all devices exist in the coordinator
    valid_ids = []
    for device_id in integration_device_ids:
        if device_id in coordinator.devices:
            valid_ids.append(device_id)
        else:
            if log_errors:
                _LOGGER.error(
                    "Device ID %s not found in coordinator data. Available devices: %s",
                    device_id,
                    list(coordinator.devices.keys()),
                )
            else:
                _LOGGER.debug("Device ID %s not found in coordinator data", device_id)

    return valid_ids


async def async_register_services(
    hass: HomeAssistant, coordinator: OmletDataCoordinator | None = None
) -> None:
    """Register services for Omlet Smart Coop."""
    domain_bucket = hass.data.setdefault(DOMAIN, {})

    # Defensive cleanup: during rapid dev prereleases, legacy fan services can linger
    # in HA if the user reloads instead of fully restarting. Remove *any* old fan
    # services except the single canonical one: set_fan_mode.
    removed: list[str] = []
    try:
        existing = hass.services.async_services().get(DOMAIN, {}) or {}
        for svc in list(existing.keys()):
            if svc in {"set_fan_mode"}:
                continue
            if svc.startswith("set_fan_") or svc.startswith("clear_fan_"):
                try:
                    hass.services.async_remove(DOMAIN, svc)
                    removed.append(svc)
                except Exception:
                    pass
    except Exception:
        # If the service registry isn't ready for introspection, fall back to a best-effort list.
        for svc in (
            "set_fan_manual_speed",
            "set_fan_time_slot",
            "clear_fan_time_slot",
            "set_fan_time_slot_1",
            "set_fan_thermostatic",
        ):
            try:
                hass.services.async_remove(DOMAIN, svc)
                removed.append(svc)
            except Exception:
                pass

    if removed:
        _LOGGER.info("Removed legacy Omlet fan services: %s", ", ".join(sorted(set(removed))))

    # Don't early-return on upgrades/reloads: make registration idempotent so new
    # services added in dev prereleases (e.g. turn_fan_on/off) still get registered
    # even if HA didn't fully restart.

    def _register(service: str, handler) -> None:
        if hass.services.has_service(DOMAIN, service):
            return
        hass.services.async_register(DOMAIN, service, handler)

    async def _targets(call: ServiceCall) -> list[tuple[OmletDataCoordinator, list[str]]]:
        """Return (coordinator, [device_ids]) for this call."""
        if coordinator is not None:
            ids = await get_integration_device_ids(hass, coordinator, call)
            return [(coordinator, ids)] if ids else []
        return await _resolve_targets(hass, call)

    async def handle_show_webhook_url(call: ServiceCall) -> None:
        """Show the webhook URL and status via notification and log."""
        try:
            # Assume single entry for this domain
            entries = hass.config_entries.async_entries(DOMAIN)
            if not entries:
                _LOGGER.error("No config entries found for %s", DOMAIN)
                return
            entry = entries[0]
            enabled = entry.options.get(CONF_ENABLE_WEBHOOKS, False)
            webhook_id = entry.data.get(CONF_WEBHOOK_ID)
            if enabled and webhook_id:
                url_info = build_webhook_url_info(hass, webhook_id)
                msg = format_webhook_url_message("Webhook enabled. URL:", url_info)
            elif enabled and not webhook_id:
                msg = "Webhooks enabled but no webhook_id yet. Toggle webhooks off/on in Options to generate one."
            else:
                msg = "Webhooks are disabled in Options. Enable them to generate a webhook URL."

            _LOGGER.info(msg)
            try:
                pn.async_create(hass, msg, title="Omlet Smart Coop Webhook")
            except Exception:  # ignore notification failures
                pass
        except Exception as err:
            _LOGGER.error("Failed to show webhook URL: %s", err)

    async def handle_regenerate_webhook_id(call: ServiceCall) -> None:
        """Regenerate the webhook ID, re-register, and notify the new URL."""
        try:
            entries = hass.config_entries.async_entries(DOMAIN)
            if not entries:
                _LOGGER.error("No config entries found for %s", DOMAIN)
                return
            entry = entries[0]

            enabled = entry.options.get(CONF_ENABLE_WEBHOOKS, False)
            new_id = rotate_omlet_webhook_id(hass, entry)

            if enabled:
                entry_bucket = hass.data.get(DOMAIN, {}).get(entry.entry_id, {}) or {}
                active_coordinator = entry_bucket.get("coordinator")
                if active_coordinator is None:
                    _LOGGER.error(
                        "Webhook ID regenerated but coordinator is not loaded; "
                        "reload the integration before testing the new URL."
                    )
                    url_info = build_webhook_url_info(hass, new_id)
                else:
                    url_info = register_omlet_webhook(
                        hass,
                        entry,
                        active_coordinator,
                        new_id,
                        source="regenerate service",
                    )
            else:
                url_info = build_webhook_url_info(hass, new_id)

            msg = (
                format_webhook_url_message(
                    "Webhook ID regenerated. New URL:",
                    url_info,
                )
                if enabled
                else format_webhook_url_message(
                    "Webhook ID regenerated while webhooks are disabled. New URL:",
                    url_info,
                )
            )
            _LOGGER.info(msg)
            try:
                pn.async_create(hass, msg, title="Omlet Smart Coop Webhook")
            except Exception:
                pass
            # Mark that we've notified for this webhook id
            try:
                hass.config_entries.async_update_entry(
                    entry,
                    data={**entry.data, CONF_WEBHOOK_ID: new_id, CONF_WEBHOOK_NOTIFIED_ID: new_id},
                )
            except Exception:
                pass
        except Exception as err:
            _LOGGER.error("Failed to regenerate webhook ID: %s", err)

    async def _run_commands(call, action, operation, *, fan_refresh=False):
        """Attempt every target and report failures after refreshing each account."""
        targets = await _targets(call)
        if not targets:
            raise ServiceValidationError("No matching Omlet devices found")

        failures = []
        first_error = None
        for coord, ids in targets:
            for device_id in ids:
                try:
                    with device_command(coord, device_id, action):
                        await operation(coord, device_id)
                except HomeAssistantError as err:
                    failures.append(str(err))
                    first_error = first_error or err
                except Exception as err:
                    failures.append(f"device {device_id}: {err}")
                    first_error = first_error or err
            try:
                await coord.async_request_refresh()
                if fan_refresh:
                    schedule_followup_refresh(hass, coord)
            except Exception as err:
                failures.append(f"refresh for {', '.join(ids)}: {err}")
                first_error = first_error or err

        if failures:
            raise HomeAssistantError("; ".join(failures)) from first_error

    async def handle_door_action(call: ServiceCall) -> None:
        action = "open" if call.service == SERVICE_OPEN_DOOR else "close"

        async def send(coord, device_id):
            await coord.api_client.execute_action(f"device/{device_id}/action/{action}")

        await _run_commands(call, action, send)

    async def handle_restart_device(call: ServiceCall) -> None:
        async def restart(coord, device_id):
            actions = coord.data.get(device_id, {}).get("actions") or []
            url = next(
                (item.get("url") for item in actions
                 if (item.get("actionValue") or "").lower() == "restart"),
                None,
            )
            await coord.api_client.execute_action(url or f"device/{device_id}/action/restart")

        await _run_commands(call, "restart", restart)

    async def handle_fan_action(call: ServiceCall) -> None:
        action = "on" if call.service == "turn_fan_on" else "off"
        force_manual = _bool_with_default(call.data.get("force_manual"), True)

        async def turn_fan(coord, device_id):
            await send_fan_action(
                coord, device_id, f"device/{device_id}/action/{action}",
                force_manual=force_manual, delay=0.5 if action == "off" else 0,
            )

        await _run_commands(call, call.service, turn_fan, fan_refresh=True)

    async def handle_update_overnight_sleep(call: ServiceCall) -> None:
        # Get configuration parameters
        poll_mode = (
            call.data.get(ATTR_POLL_MODE, POLL_MODE_POWER_SAVINGS).strip().lower()
        )
        if poll_mode == POLL_MODE_RESPONSIVE:
            poll_freq = POLL_FREQ_RESPONSIVE
        elif poll_mode == POLL_MODE_POWER_SAVINGS:
            poll_freq = POLL_FREQ_POWER_SAVINGS
        elif poll_mode == POLL_MODE_NOTIFICATIONS_ONLY:
            poll_freq = POLL_FREQ_NOTIFICATIONS_ONLY
        else:
            poll_mode = POLL_MODE_POWER_SAVINGS
            poll_freq = POLL_FREQ_POWER_SAVINGS
            _LOGGER.warning(
                "Invalid poll mode provided: %s. Defaulting to power savings.",
                poll_mode,
            )

        # Process time settings
        start_time = call.data.get(ATTR_START_TIME, "23:00")
        end_time = call.data.get(ATTR_END_TIME, "05:00")

        if not isinstance(start_time, str):
            start_time = start_time.strftime("%H:%M")
        else:
            start_time_parts = start_time.split(":")
            start_time = (
                f"{start_time_parts[0]:0>2}:{start_time_parts[1]:0>2}"
                if len(start_time_parts) >= 2
                else "23:00"
            )

        if not isinstance(end_time, str):
            end_time = end_time.strftime("%H:%M")
        else:
            end_time_parts = end_time.split(":")
            end_time = (
                f"{end_time_parts[0]:0>2}:{end_time_parts[1]:0>2}"
                if len(end_time_parts) >= 2
                else "05:00"
            )

        updated_config = {
            "general": {
                "updateFrequency": 86400,
                "overnightSleepEnable": call.data.get(ATTR_ENABLED, True),
                "overnightSleepStart": start_time,
                "overnightSleepEnd": end_time,
                "pollFreq": poll_freq,
                "statusUpdatePeriod": 21600,
            }
        }

        async def update(coord, device_id):
            await coord.api_client.patch_device_configuration(device_id, updated_config)

        await _run_commands(call, "update_overnight_sleep", update)

    async def handle_update_door_schedule(call: ServiceCall) -> None:
        door_mode = call.data.get(ATTR_DOOR_MODE)
        if door_mode not in VALID_DOOR_MODES:
            raise ServiceValidationError("Invalid door mode")

        async def update(coord, device_id):
            # Get current configuration for this device
            current_config = await coord.api_client.get_device_configuration(device_id)
            door_config = current_config.get("door", {})

            # Apply door mode settings
            door_config["openMode"] = door_mode
            door_config["closeMode"] = door_mode

            # Handle time settings if mode is "time"
            if door_mode == "time":
                if ATTR_OPEN_TIME in call.data:
                    open_time = call.data[ATTR_OPEN_TIME]
                    if not isinstance(open_time, str):
                        open_time = open_time.strftime("%H:%M")
                    else:
                        open_time_parts = open_time.split(":")
                        open_time = (
                            f"{open_time_parts[0]:0>2}:{open_time_parts[1]:0>2}"
                            if len(open_time_parts) >= 2
                            else "00:00"
                        )
                    door_config["openTime"] = open_time

                if ATTR_CLOSE_TIME in call.data:
                    close_time = call.data[ATTR_CLOSE_TIME]
                    if not isinstance(close_time, str):
                        close_time = close_time.strftime("%H:%M")
                    else:
                        close_time_parts = close_time.split(":")
                        close_time = (
                            f"{close_time_parts[0]:0>2}:{close_time_parts[1]:0>2}"
                            if len(close_time_parts) >= 2
                            else "00:00"
                        )
                    door_config["closeTime"] = close_time

            # Handle light settings if mode is "light"
            elif door_mode == "light":
                field_mapping = {
                    "open_light_level": "openLightLevel",
                    "close_light_level": "closeLightLevel",
                    "open_delay": "openDelay",
                    "close_delay": "closeDelay",
                }

                for service_field, api_field in field_mapping.items():
                    if service_field in call.data:
                        door_config[api_field] = call.data[service_field]

            await coord.api_client.patch_device_configuration(device_id, {"door": door_config})

        await _run_commands(call, "update_door_schedule", update)

    async def handle_update_feeder_schedule(call: ServiceCall) -> None:
        feeder_patch = _feeder_schedule_patch(call.data)

        async def update(coord, device_id):
            await coord.api_client.patch_device_configuration(device_id, {"feeder": feeder_patch})

        await _run_commands(call, "update_feeder_schedule", update)

    async def handle_set_fan_mode(call: ServiceCall) -> None:
        mode = (call.data.get("mode") or "").lower()
        # Omlet uses "temperature" for thermostatic mode; accept legacy "thermostatic" too.
        if mode == "thermostatic":
            mode = "temperature"
        if mode not in {"manual", "time", "temperature"}:
            raise ServiceValidationError("Invalid fan mode")
        patch: dict[str, Any] = {"mode": mode}

        # Manual mode: optional manual speed (Low/Medium/High).
        manual_speed = call.data.get("manual_speed")
        if mode == "manual" and manual_speed is not None:
            manual_speed = str(manual_speed).lower()
            if manual_speed not in FAN_SPEED_MAP:
                raise ServiceValidationError("Invalid manual speed")
            patch["manualSpeed"] = FAN_SPEED_MAP[manual_speed]

        # Time mode: optional slot config and/or clear.
        # Time slot settings are valid regardless of current mode; only set
        # mode="time" if the caller explicitly chose Time mode.
        # Clearing is driven by `clear_slot` (new behavior). We still accept
        # legacy `clear_time_slot` boolean for older calls.
        clear_slot_sel = call.data.get("clear_slot")
        clear_requested = bool(clear_slot_sel is not None) or _bool_with_default(
            call.data.get("clear_time_slot"), False
        )
        on_time = _fmt_time_hhmm(call.data.get("on_time"))
        off_time = _fmt_time_hhmm(call.data.get("off_time"))
        time_speed = call.data.get("time_speed")
        update_requested = bool(on_time or off_time or time_speed is not None)
        if clear_requested and update_requested:
            raise ServiceValidationError(
                "Cannot update time slot while clearing. Use either on_time/off_time/time_speed or clear_slot."
            )
        has_time_fields = bool(clear_requested or on_time or off_time or time_speed is not None)

        if has_time_fields:
            # Updating slot: allow 1-4 (slot 1 is allowed for updates).
            time_slot = call.data.get("time_slot")
            # Back-compat: if old field "slot" is provided and NOT clearing, treat it as time_slot.
            if time_slot is None and call.data.get("slot") is not None and not clear_requested:
                time_slot = call.data.get("slot")

            if time_slot is not None:
                try:
                    slot_i = int(time_slot)
                except (TypeError, ValueError):
                    raise ServiceValidationError("Invalid time slot")
                if slot_i not in (1, 2, 3, 4):
                    raise ServiceValidationError("Invalid time slot")
            else:
                slot_i = 1

            # Back-compat: if old field "slot" is provided and clearing, treat it as clear_slot selector.
            if clear_slot_sel is None and call.data.get("slot") is not None and clear_requested:
                clear_slot_sel = call.data.get("slot")

            if on_time:
                patch[f"timeOn{slot_i}"] = on_time
            if off_time:
                patch[f"timeOff{slot_i}"] = off_time

            if time_speed is not None:
                time_speed = str(time_speed).lower()
                if time_speed not in FAN_SPEED_MAP:
                    raise ServiceValidationError("Invalid time speed")
                patch[f"timeSpeed{slot_i}"] = FAN_SPEED_MAP[time_speed]

            # If the user asked to clear the slot, make sure that wins even if
            # the service UI sent other fields (it often retains prior values).
            if clear_requested:
                if clear_slot_sel is not None:
                    try:
                        clear_i = int(clear_slot_sel)
                    except (TypeError, ValueError):
                        raise ServiceValidationError("Invalid clear slot")
                    # Accept:
                    # - New behavior: 2-4 are direct API slots
                    # - Legacy behavior: 1-3 map to API slots 2-4
                    if clear_i in (2, 3, 4):
                        clear_slot_i = clear_i
                    elif clear_i in (1, 2, 3):
                        clear_slot_i = clear_i + 1
                    else:
                        raise ServiceValidationError("Invalid clear slot")
                else:
                    clear_slot_i = 2

                patch[f"timeOn{clear_slot_i}"] = "00:00"
                patch[f"timeOff{clear_slot_i}"] = "00:00"
                # Reset speed as well to avoid Omlet treating the slot as configured.
                patch[f"timeSpeed{clear_slot_i}"] = 100
                _LOGGER.debug("Clearing time slot %s (API slot %s)", clear_slot_sel, clear_slot_i)

        # Thermostatic mode (API mode="temperature"): optional temp on/off + speed.
        if mode == "temperature":
            if call.data.get("temp_on") is not None:
                api_val = TemperatureConverter.convert(
                    float(call.data["temp_on"]),
                    hass.config.units.temperature_unit,
                    UnitOfTemperature.CELSIUS,
                )
                patch["tempOn"] = int(round(api_val))
            if call.data.get("temp_off") is not None:
                api_val = TemperatureConverter.convert(
                    float(call.data["temp_off"]),
                    hass.config.units.temperature_unit,
                    UnitOfTemperature.CELSIUS,
                )
                patch["tempOff"] = int(round(api_val))
            thermo_speed = call.data.get("thermostatic_speed")
            if thermo_speed is not None:
                thermo_speed = str(thermo_speed).lower()
                if thermo_speed not in FAN_SPEED_MAP:
                    raise ServiceValidationError("Invalid thermostatic speed")
                patch["tempSpeed"] = FAN_SPEED_MAP[thermo_speed]

        apply_immediately = _bool_with_default(call.data.get("apply_immediately"), True)

        async def update(coord, device_id):
            await apply_fan_settings(coord, device_id, patch, apply_immediately)

        await _run_commands(call, "set_fan_mode", update, fan_refresh=True)

    # Register all services (idempotent)
    _register(SERVICE_OPEN_DOOR, handle_door_action)
    _register(SERVICE_CLOSE_DOOR, handle_door_action)
    _register(SERVICE_RESTART_DEVICE, handle_restart_device)
    _register(SERVICE_UPDATE_OVERNIGHT_SLEEP, handle_update_overnight_sleep)
    _register(SERVICE_UPDATE_DOOR_SCHEDULE, handle_update_door_schedule)
    _register(SERVICE_UPDATE_FEEDER_SCHEDULE, handle_update_feeder_schedule)
    _register(SERVICE_SHOW_WEBHOOK_URL, handle_show_webhook_url)
    _register("regenerate_webhook_id", handle_regenerate_webhook_id)
    _register("turn_fan_on", handle_fan_action)
    _register("turn_fan_off", handle_fan_action)
    _register("set_fan_mode", handle_set_fan_mode)
    domain_bucket["_services_registered"] = True


def async_remove_services(hass: HomeAssistant) -> None:
    """Remove services for Omlet Smart Coop."""
    for service in [
        SERVICE_OPEN_DOOR,
        SERVICE_CLOSE_DOOR,
        SERVICE_UPDATE_OVERNIGHT_SLEEP,
        SERVICE_UPDATE_DOOR_SCHEDULE,
    SERVICE_UPDATE_FEEDER_SCHEDULE,
        SERVICE_SHOW_WEBHOOK_URL,
        "regenerate_webhook_id",
        "turn_fan_on",
        "turn_fan_off",
        "set_fan_mode",
    ]:
        hass.services.async_remove(DOMAIN, service)
    try:
        hass.data.get(DOMAIN, {}).pop("_services_registered", None)
    except Exception:
        pass
