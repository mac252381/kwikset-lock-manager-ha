"""Config flow for Kwikset Lock Manager."""

from __future__ import annotations

from typing import Any

import voluptuous as vol

from homeassistant import config_entries
from homeassistant.const import CONF_NAME
from homeassistant.helpers import selector

from .const import (
    CONF_BATTERY_ENTITY_ID,
    CONF_DOOR_SENSOR_ENTITY_ID,
    CONF_LOCK_ENTITY_ID,
    CONF_NOTIFY_SERVICE,
    DEFAULT_BATTERY_ENTITY_ID,
    DEFAULT_LOCK_ENTITY_ID,
    DOMAIN,
    NAME,
)


class KwiksetLockManagerConfigFlow(config_entries.ConfigFlow, domain=DOMAIN):
    """Handle a config flow."""

    VERSION = 1

    async def async_step_user(self, user_input: dict[str, Any] | None = None):
        """Configure the lock manager."""

        errors: dict[str, str] = {}
        if user_input is not None:
            lock_entity_id = user_input[CONF_LOCK_ENTITY_ID]
            await self.async_set_unique_id(lock_entity_id)
            self._abort_if_unique_id_configured()
            return self.async_create_entry(
                title=user_input.get(CONF_NAME) or NAME,
                data={
                    CONF_LOCK_ENTITY_ID: lock_entity_id,
                    CONF_BATTERY_ENTITY_ID: user_input.get(CONF_BATTERY_ENTITY_ID) or "",
                    CONF_DOOR_SENSOR_ENTITY_ID: user_input.get(CONF_DOOR_SENSOR_ENTITY_ID) or "",
                    CONF_NOTIFY_SERVICE: user_input.get(CONF_NOTIFY_SERVICE) or "",
                },
            )

        return self.async_show_form(
            step_id="user",
            data_schema=_schema(),
            errors=errors,
        )

    @staticmethod
    def async_get_options_flow(config_entry: config_entries.ConfigEntry):
        """Return the options flow."""

        return KwiksetLockManagerOptionsFlow(config_entry)


class KwiksetLockManagerOptionsFlow(config_entries.OptionsFlow):
    """Handle options."""

    def __init__(self, config_entry: config_entries.ConfigEntry) -> None:
        """Initialize options flow."""

        self.config_entry = config_entry

    async def async_step_init(self, user_input: dict[str, Any] | None = None):
        """Manage options."""

        if user_input is not None:
            return self.async_create_entry(title="", data=user_input)

        current = {**self.config_entry.data, **self.config_entry.options}
        return self.async_show_form(step_id="init", data_schema=_schema(current))


def _schema(defaults: dict[str, Any] | None = None) -> vol.Schema:
    """Return a config/options schema."""

    defaults = defaults or {}
    return vol.Schema(
        {
            vol.Optional(CONF_NAME, default=defaults.get(CONF_NAME, NAME)): selector.TextSelector(),
            vol.Required(
                CONF_LOCK_ENTITY_ID,
                default=defaults.get(CONF_LOCK_ENTITY_ID, DEFAULT_LOCK_ENTITY_ID),
            ): selector.EntitySelector(selector.EntitySelectorConfig(domain="lock")),
            vol.Optional(
                CONF_BATTERY_ENTITY_ID,
                default=defaults.get(CONF_BATTERY_ENTITY_ID, DEFAULT_BATTERY_ENTITY_ID),
            ): selector.EntitySelector(selector.EntitySelectorConfig(domain="sensor")),
            vol.Optional(
                CONF_DOOR_SENSOR_ENTITY_ID,
                default=defaults.get(CONF_DOOR_SENSOR_ENTITY_ID, ""),
            ): selector.EntitySelector(selector.EntitySelectorConfig(domain=["binary_sensor", "sensor"])),
            vol.Optional(
                CONF_NOTIFY_SERVICE,
                default=defaults.get(CONF_NOTIFY_SERVICE, ""),
            ): selector.TextSelector(),
        }
    )
