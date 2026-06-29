"""WebSocket API for the Kwikset Lock Manager frontend card."""

from __future__ import annotations

from typing import Any

import voluptuous as vol

from homeassistant.components import websocket_api
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError

from .const import (
    ATTR_CONFIG_ENTRY_ID,
    ATTR_CONFIRM_PIN,
    ATTR_CREDENTIAL_SLOT,
    ATTR_END_DATETIME,
    ATTR_METADATA,
    ATTR_PIN,
    ATTR_USER_ID,
    DOMAIN,
)


def async_register_websocket_api(hass: HomeAssistant) -> None:
    """Register WebSocket commands."""

    websocket_api.async_register_command(hass, websocket_get_data)
    websocket_api.async_register_command(hass, websocket_refresh_capabilities)
    websocket_api.async_register_command(hass, websocket_refresh_users)
    websocket_api.async_register_command(hass, websocket_create_or_update_user)
    websocket_api.async_register_command(hass, websocket_set_pin)
    websocket_api.async_register_command(hass, websocket_activate_user)
    websocket_api.async_register_command(hass, websocket_deactivate_user)
    websocket_api.async_register_command(hass, websocket_delete_credential)
    websocket_api.async_register_command(hass, websocket_delete_user)
    websocket_api.async_register_command(hass, websocket_expire_user_now)
    websocket_api.async_register_command(hass, websocket_reconcile_schedules)
    websocket_api.async_register_command(hass, websocket_export_metadata)
    websocket_api.async_register_command(hass, websocket_import_metadata)
    websocket_api.async_register_command(hass, websocket_update_settings)


def _manager(hass: HomeAssistant, msg: dict[str, Any]):
    """Resolve a manager lazily to avoid import cycles."""

    from . import async_get_manager

    return async_get_manager(hass, msg.get(ATTR_CONFIG_ENTRY_ID))


def _send_error(connection, msg: dict[str, Any], err: Exception) -> None:
    """Send a sanitized error."""

    connection.send_error(msg["id"], "kwikset_lock_manager_error", str(err))


@websocket_api.websocket_command(
    {vol.Required("type"): f"{DOMAIN}/get_data", vol.Optional(ATTR_CONFIG_ENTRY_ID): str}
)
@websocket_api.async_response
async def websocket_get_data(hass: HomeAssistant, connection, msg: dict[str, Any]) -> None:
    """Return safe state for the card."""

    try:
        connection.send_result(msg["id"], await _manager(hass, msg).async_get_data())
    except HomeAssistantError as err:
        _send_error(connection, msg, err)


@websocket_api.websocket_command(
    {vol.Required("type"): f"{DOMAIN}/refresh_capabilities", vol.Optional(ATTR_CONFIG_ENTRY_ID): str}
)
@websocket_api.async_response
async def websocket_refresh_capabilities(hass: HomeAssistant, connection, msg: dict[str, Any]) -> None:
    """Refresh capabilities."""

    try:
        await _manager(hass, msg).async_refresh_capabilities()
        connection.send_result(msg["id"], await _manager(hass, msg).async_get_data())
    except HomeAssistantError as err:
        _send_error(connection, msg, err)


@websocket_api.websocket_command(
    {vol.Required("type"): f"{DOMAIN}/refresh_users", vol.Optional(ATTR_CONFIG_ENTRY_ID): str}
)
@websocket_api.async_response
async def websocket_refresh_users(hass: HomeAssistant, connection, msg: dict[str, Any]) -> None:
    """Refresh users."""

    try:
        await _manager(hass, msg).async_refresh_users()
        connection.send_result(msg["id"], await _manager(hass, msg).async_get_data())
    except HomeAssistantError as err:
        _send_error(connection, msg, err)


@websocket_api.websocket_command(
    {
        vol.Required("type"): f"{DOMAIN}/create_or_update_user",
        vol.Optional(ATTR_CONFIG_ENTRY_ID): str,
        vol.Required("payload"): dict,
    }
)
@websocket_api.require_admin
@websocket_api.async_response
async def websocket_create_or_update_user(hass: HomeAssistant, connection, msg: dict[str, Any]) -> None:
    """Create or update a user."""

    try:
        await _manager(hass, msg).async_create_or_update_user(msg["payload"])
        connection.send_result(msg["id"], await _manager(hass, msg).async_get_data())
    except Exception as err:  # noqa: BLE001
        _send_error(connection, msg, err)


@websocket_api.websocket_command(
    {
        vol.Required("type"): f"{DOMAIN}/set_pin",
        vol.Optional(ATTR_CONFIG_ENTRY_ID): str,
        vol.Required(ATTR_USER_ID): int,
        vol.Required(ATTR_PIN): str,
        vol.Optional(ATTR_CONFIRM_PIN): str,
        vol.Optional(ATTR_CREDENTIAL_SLOT): int,
    }
)
@websocket_api.require_admin
@websocket_api.async_response
async def websocket_set_pin(hass: HomeAssistant, connection, msg: dict[str, Any]) -> None:
    """Set a PIN."""

    try:
        await _manager(hass, msg).async_set_pin(
            msg[ATTR_USER_ID],
            msg[ATTR_PIN],
            msg.get(ATTR_CONFIRM_PIN),
            msg.get(ATTR_CREDENTIAL_SLOT),
        )
        connection.send_result(msg["id"], await _manager(hass, msg).async_get_data())
    except Exception as err:  # noqa: BLE001
        _send_error(connection, msg, err)


@websocket_api.websocket_command(
    {vol.Required("type"): f"{DOMAIN}/activate_user", vol.Optional(ATTR_CONFIG_ENTRY_ID): str, vol.Required(ATTR_USER_ID): int}
)
@websocket_api.require_admin
@websocket_api.async_response
async def websocket_activate_user(hass: HomeAssistant, connection, msg: dict[str, Any]) -> None:
    """Activate a user."""

    try:
        await _manager(hass, msg).async_activate_user(msg[ATTR_USER_ID])
        connection.send_result(msg["id"], await _manager(hass, msg).async_get_data())
    except Exception as err:  # noqa: BLE001
        _send_error(connection, msg, err)


@websocket_api.websocket_command(
    {vol.Required("type"): f"{DOMAIN}/deactivate_user", vol.Optional(ATTR_CONFIG_ENTRY_ID): str, vol.Required(ATTR_USER_ID): int}
)
@websocket_api.require_admin
@websocket_api.async_response
async def websocket_deactivate_user(hass: HomeAssistant, connection, msg: dict[str, Any]) -> None:
    """Deactivate a user."""

    try:
        await _manager(hass, msg).async_deactivate_user(msg[ATTR_USER_ID])
        connection.send_result(msg["id"], await _manager(hass, msg).async_get_data())
    except Exception as err:  # noqa: BLE001
        _send_error(connection, msg, err)


@websocket_api.websocket_command(
    {
        vol.Required("type"): f"{DOMAIN}/delete_credential",
        vol.Optional(ATTR_CONFIG_ENTRY_ID): str,
        vol.Required(ATTR_USER_ID): int,
        vol.Optional(ATTR_CREDENTIAL_SLOT): int,
    }
)
@websocket_api.require_admin
@websocket_api.async_response
async def websocket_delete_credential(hass: HomeAssistant, connection, msg: dict[str, Any]) -> None:
    """Delete a credential."""

    try:
        await _manager(hass, msg).async_delete_credential(msg[ATTR_USER_ID], msg.get(ATTR_CREDENTIAL_SLOT))
        connection.send_result(msg["id"], await _manager(hass, msg).async_get_data())
    except Exception as err:  # noqa: BLE001
        _send_error(connection, msg, err)


@websocket_api.websocket_command(
    {vol.Required("type"): f"{DOMAIN}/delete_user", vol.Optional(ATTR_CONFIG_ENTRY_ID): str, vol.Required(ATTR_USER_ID): int}
)
@websocket_api.require_admin
@websocket_api.async_response
async def websocket_delete_user(hass: HomeAssistant, connection, msg: dict[str, Any]) -> None:
    """Delete a user."""

    try:
        await _manager(hass, msg).async_delete_user(msg[ATTR_USER_ID])
        connection.send_result(msg["id"], await _manager(hass, msg).async_get_data())
    except Exception as err:  # noqa: BLE001
        _send_error(connection, msg, err)


@websocket_api.websocket_command(
    {vol.Required("type"): f"{DOMAIN}/expire_user_now", vol.Optional(ATTR_CONFIG_ENTRY_ID): str, vol.Required(ATTR_USER_ID): int}
)
@websocket_api.require_admin
@websocket_api.async_response
async def websocket_expire_user_now(hass: HomeAssistant, connection, msg: dict[str, Any]) -> None:
    """Expire a user immediately."""

    try:
        await _manager(hass, msg).async_expire_user_now(msg[ATTR_USER_ID])
        connection.send_result(msg["id"], await _manager(hass, msg).async_get_data())
    except Exception as err:  # noqa: BLE001
        _send_error(connection, msg, err)


@websocket_api.websocket_command(
    {vol.Required("type"): f"{DOMAIN}/reconcile_schedules", vol.Optional(ATTR_CONFIG_ENTRY_ID): str}
)
@websocket_api.require_admin
@websocket_api.async_response
async def websocket_reconcile_schedules(hass: HomeAssistant, connection, msg: dict[str, Any]) -> None:
    """Reconcile schedules."""

    try:
        await _manager(hass, msg).async_reconcile_schedules()
        connection.send_result(msg["id"], await _manager(hass, msg).async_get_data())
    except Exception as err:  # noqa: BLE001
        _send_error(connection, msg, err)


@websocket_api.websocket_command(
    {vol.Required("type"): f"{DOMAIN}/export_metadata", vol.Optional(ATTR_CONFIG_ENTRY_ID): str}
)
@websocket_api.require_admin
@websocket_api.async_response
async def websocket_export_metadata(hass: HomeAssistant, connection, msg: dict[str, Any]) -> None:
    """Export metadata."""

    try:
        connection.send_result(msg["id"], await _manager(hass, msg).async_export_metadata())
    except Exception as err:  # noqa: BLE001
        _send_error(connection, msg, err)


@websocket_api.websocket_command(
    {
        vol.Required("type"): f"{DOMAIN}/import_metadata",
        vol.Optional(ATTR_CONFIG_ENTRY_ID): str,
        vol.Required(ATTR_METADATA): dict,
    }
)
@websocket_api.require_admin
@websocket_api.async_response
async def websocket_import_metadata(hass: HomeAssistant, connection, msg: dict[str, Any]) -> None:
    """Import metadata."""

    try:
        connection.send_result(msg["id"], await _manager(hass, msg).async_import_metadata(msg[ATTR_METADATA]))
    except Exception as err:  # noqa: BLE001
        _send_error(connection, msg, err)


@websocket_api.websocket_command(
    {
        vol.Required("type"): f"{DOMAIN}/update_settings",
        vol.Optional(ATTR_CONFIG_ENTRY_ID): str,
        vol.Required("settings"): dict,
    }
)
@websocket_api.require_admin
@websocket_api.async_response
async def websocket_update_settings(hass: HomeAssistant, connection, msg: dict[str, Any]) -> None:
    """Update local settings."""

    try:
        connection.send_result(msg["id"], await _manager(hass, msg).async_update_settings(msg["settings"]))
    except Exception as err:  # noqa: BLE001
        _send_error(connection, msg, err)
