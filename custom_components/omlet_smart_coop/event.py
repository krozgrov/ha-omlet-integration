"""Device command failures available to automations."""

from homeassistant.components.event import EventEntity
from homeassistant.core import callback

from .const import DOMAIN
from .entity import OmletEntity, build_entity_unique_id, should_add_entity


async def async_setup_entry(hass, config_entry, async_add_entities):
    """Register a command failure event for each Omlet device."""
    coordinator = hass.data[DOMAIN][config_entry.entry_id]["coordinator"]
    async_add_entities(
        OmletCommandFailed(coordinator, device_id)
        for device_id, data in coordinator.data.items()
        if should_add_entity(
            hass, "event", build_entity_unique_id(data, device_id, "command_failed")
        )
    )


class OmletCommandFailed(OmletEntity, EventEntity):
    """Publish the latest failure even during a polling outage."""

    _attr_has_entity_name = True
    _attr_translation_key = "command_failed"
    _attr_event_types = ["command_failed"]

    def __init__(self, coordinator, device_id):
        super().__init__(coordinator, device_id)
        self._attr_unique_id = build_entity_unique_id(
            self._device_data, device_id, "command_failed"
        )

    @property
    def available(self) -> bool:
        """Failure reporting is local and independent of cloud connectivity."""
        return True

    async def async_added_to_hass(self):
        await super().async_added_to_hass()
        listeners = self.coordinator.command_failure_listeners
        listeners.add(self._handle_failure)
        self.async_on_remove(lambda: listeners.discard(self._handle_failure))

    @callback
    def _handle_failure(self, device_id, attributes):
        if device_id == self.current_device_id:
            self._trigger_event("command_failed", attributes)
            self.async_write_ha_state()
