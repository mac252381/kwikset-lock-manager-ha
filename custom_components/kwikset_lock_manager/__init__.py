"""Kwikset Lock Manager custom integration."""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Any

import voluptuous as vol

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, ServiceCall, SupportsResponse
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers.typing import ConfigType

from .const import (
    ATTR_ACTIVE,
    ATTR_ALLOWED_DAYS,
    ATTR_ALLOWED_END_TIME,
    ATTR_ALLOWED_START_TIME,
    ATTR_CATEGORY,
    ATTR_CONFIG_ENTRY_ID,
    ATTR_CONFIRM_PIN,
    ATTR_CREDENTIAL_RULE,
    ATTR_CREDENTIAL_SLOT,
    ATTR_DISPLAY_NAME,
    ATTR_END_DATETIME,
    ATTR_EXPIRATION_BEHAVIOR,
    ATTR_METADATA,
    ATTR_NOTES,
    ATTR_PIN,
    ATTR_SCHEDULE_TYPE,
    ATTR_START_DATETIME,
    ATTR_USER_ID,
    ATTR_USER_TYPE,
    CATEGORIES,
    CREDENTIAL_RULE_SINGLE,
    DOMAIN,
    EXPIRATION_BEHAVIORS,
    FRONTEND_CARD_FILENAME,
    FRONTEND_URL_BASE,
    VERSION,
    SCHEDULE_TYPES,
    SERVICE_ACTIVATE_USER,
    SERVICE_CREATE_OR_UPDATE_USER,
    SERVICE_CREATE_TEMPORARY_USER,
    SERVICE_DEACTIVATE_USER,
    SERVICE_DELETE_CREDENTIAL,
    SERVICE_DELETE_USER,
    SERVICE_EXPIRE_USER_NOW,
    SERVICE_EXPORT_METADATA,
    SERVICE_EXTEND_TEMPORARY_USER,
    SERVICE_IMPORT_METADATA,
    SERVICE_RECONCILE_SCHEDULES,
    SERVICE_REFRESH_CAPABILITIES,
    SERVICE_REFRESH_USERS,
    SERVICE_SET_PIN,
    SUPPORTED_USER_TYPES,
)
from .coordinator import KwiksetLockManager
from .storage import KwiksetLockManagerStore
from .websocket_api import async_register_websocket_api

_LOGGER = logging.getLogger(__name__)

PLATFORMS: list[str] = []
FRONTEND_DIR = Path(__file__).parent / "frontend"

BASE_SERVICE_SCHEMA = vol.Schema({vol.Optional(ATTR_CONFIG_ENTRY_ID): cv.string})

USER_SERVICE_SCHEMA = BASE_SERVICE_SCHEMA.extend(
    {
        vol.Optional(ATTR_USER_ID): vol.All(vol.Coerce(int), vol.Range(min=1, max=250)),
        vol.Optional(ATTR_DISPLAY_NAME): cv.string,
        vol.Optional(ATTR_CATEGORY): vol.In(CATEGORIES),
        vol.Optional(ATTR_USER_TYPE, default="general"): vol.In(SUPPORTED_USER_TYPES),
        vol.Optional(ATTR_CREDENTIAL_RULE, default=CREDENTIAL_RULE_SINGLE): vol.In([CREDENTIAL_RULE_SINGLE]),
        vol.Optional(ATTR_ACTIVE, default=True): cv.boolean,
        vol.Optional(ATTR_PIN): cv.string,
        vol.Optional(ATTR_CONFIRM_PIN): cv.string,
        vol.Optional(ATTR_CREDENTIAL_SLOT): vol.All(vol.Coerce(int), vol.Range(min=1, max=250)),
        vol.Optional(ATTR_SCHEDULE_TYPE, default="permanent"): vol.In(SCHEDULE_TYPES),
        vol.Optional(ATTR_START_DATETIME): cv.string,
        vol.Optional(ATTR_END_DATETIME): cv.string,
        vol.Optional(ATTR_ALLOWED_DAYS): vol.All(cv.ensure_list, [cv.string]),
        vol.Optional(ATTR_ALLOWED_START_TIME): cv.string,
        vol.Optional(ATTR_ALLOWED_END_TIME): cv.string,
        vol.Optional(ATTR_EXPIRATION_BEHAVIOR): vol.In(EXPIRATION_BEHAVIORS),
        vol.Optional(ATTR_NOTES): cv.string,
    }
)

USER_ID_SCHEMA = BASE_SERVICE_SCHEMA.extend(
    {vol.Required(ATTR_USER_ID): vol.All(vol.Coerce(int), vol.Range(min=1, max=250))}
)

SET_PIN_SCHEMA = USER_ID_SCHEMA.extend(
    {
        vol.Required(ATTR_PIN): cv.string,
        vol.Optional(ATTR_CONFIRM_PIN): cv.string,
        vol.Optional(ATTR_CREDENTIAL_SLOT): vol.All(vol.Coerce(int), vol.Range(min=1, max=250)),
    }
)

DELETE_CREDENTIAL_SCHEMA = USER_ID_SCHEMA.extend(
    {vol.Optional(ATTR_CREDENTIAL_SLOT): vol.All(vol.Coerce(int), vol.Range(min=1, max=250))}
)

EXTEND_TEMPORARY_SCHEMA = USER_ID_SCHEMA.extend({vol.Required(ATTR_END_DATETIME): cv.string})

IMPORT_SCHEMA = BASE_SERVICE_SCHEMA.extend({vol.Required(ATTR_METADATA): dict})


async def async_setup(hass: HomeAssistant, config: ConfigType) -> bool:
    """Set up global services and WebSocket commands."""

    hass.data.setdefault(DOMAIN, {"managers": {}, "services_registered": False})
    if not hass.data[DOMAIN]["services_registered"]:
        _register_services(hass)
        async_register_websocket_api(hass)
        await _async_register_frontend(hass)
        hass.data[DOMAIN]["services_registered"] = True
    return True


async def _async_register_frontend(hass: HomeAssistant) -> None:
    """Serve the bundled card from the integration so it updates with it.

    Dashboard resource: /kwikset_lock_manager_static/kwikset-lock-manager-card.js?v=<version>
    The old /local/kwikset_lock_manager/ copy keeps working if you prefer it.
    """

    card = FRONTEND_DIR / FRONTEND_CARD_FILENAME
    if getattr(hass, "http", None) is None or not card.is_file():
        return
    try:
        from homeassistant.components.http import StaticPathConfig  # noqa: PLC0415

        await hass.http.async_register_static_paths(
            [StaticPathConfig(FRONTEND_URL_BASE, str(FRONTEND_DIR), cache_headers=False)]
        )
        _LOGGER.debug("Serving Kwikset Lock Manager card v%s at %s/%s", VERSION, FRONTEND_URL_BASE, FRONTEND_CARD_FILENAME)
    except Exception as err:  # noqa: BLE001 - the card is optional; never block setup
        _LOGGER.warning("Could not register Kwikset Lock Manager card path: %s", err)


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Set up a config entry."""

    hass.data.setdefault(DOMAIN, {"managers": {}, "services_registered": False})
    store = KwiksetLockManagerStore(hass, entry.entry_id)
    manager = KwiksetLockManager(hass, entry, store)
    hass.data[DOMAIN]["managers"][entry.entry_id] = manager
    await manager.async_initialize()
    entry.async_on_unload(entry.add_update_listener(_async_update_listener))
    return True


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Unload a config entry."""

    manager = hass.data.get(DOMAIN, {}).get("managers", {}).pop(entry.entry_id, None)
    if manager:
        await manager.async_unload()
    return True


async def _async_update_listener(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """Reload when options change."""

    await hass.config_entries.async_reload(entry.entry_id)


def async_get_manager(hass: HomeAssistant, entry_id: str | None = None) -> KwiksetLockManager:
    """Return the requested manager, or the first configured manager."""

    managers: dict[str, KwiksetLockManager] = hass.data.get(DOMAIN, {}).get("managers", {})
    if entry_id:
        manager = managers.get(entry_id)
        if not manager:
            raise HomeAssistantError(f"No loaded {DOMAIN} entry for {entry_id}")
        return manager
    if not managers:
        raise HomeAssistantError("Kwikset Lock Manager is not configured")
    return next(iter(managers.values()))


def _register_services(hass: HomeAssistant) -> None:
    """Register custom integration services."""

    async def handle_service(call: ServiceCall) -> Any:
        manager = async_get_manager(hass, call.data.get(ATTR_CONFIG_ENTRY_ID))
        payload = dict(call.data)
        payload.pop(ATTR_CONFIG_ENTRY_ID, None)

        if call.service == SERVICE_REFRESH_CAPABILITIES:
            return await manager.async_refresh_capabilities()
        if call.service == SERVICE_REFRESH_USERS:
            return await manager.async_refresh_users()
        if call.service == SERVICE_CREATE_OR_UPDATE_USER:
            return await manager.async_create_or_update_user(payload)
        if call.service == SERVICE_SET_PIN:
            return await manager.async_set_pin(
                payload[ATTR_USER_ID],
                payload[ATTR_PIN],
                payload.get(ATTR_CONFIRM_PIN),
                payload.get(ATTR_CREDENTIAL_SLOT),
            )
        if call.service == SERVICE_ACTIVATE_USER:
            await manager.async_activate_user(payload[ATTR_USER_ID])
            return None
        if call.service == SERVICE_DEACTIVATE_USER:
            await manager.async_deactivate_user(payload[ATTR_USER_ID])
            return None
        if call.service == SERVICE_DELETE_CREDENTIAL:
            await manager.async_delete_credential(payload[ATTR_USER_ID], payload.get(ATTR_CREDENTIAL_SLOT))
            return None
        if call.service == SERVICE_DELETE_USER:
            await manager.async_delete_user(payload[ATTR_USER_ID])
            return None
        if call.service == SERVICE_CREATE_TEMPORARY_USER:
            return await manager.async_create_temporary_user(payload)
        if call.service == SERVICE_EXTEND_TEMPORARY_USER:
            await manager.async_extend_temporary_user(payload[ATTR_USER_ID], payload[ATTR_END_DATETIME])
            return None
        if call.service == SERVICE_EXPIRE_USER_NOW:
            await manager.async_expire_user_now(payload[ATTR_USER_ID])
            return None
        if call.service == SERVICE_RECONCILE_SCHEDULES:
            await manager.async_reconcile_schedules()
            return None
        if call.service == SERVICE_EXPORT_METADATA:
            return await manager.async_export_metadata()
        if call.service == SERVICE_IMPORT_METADATA:
            return await manager.async_import_metadata(payload[ATTR_METADATA])
        raise HomeAssistantError(f"Unsupported service {call.service}")

    service_schemas = {
        SERVICE_REFRESH_CAPABILITIES: BASE_SERVICE_SCHEMA,
        SERVICE_REFRESH_USERS: BASE_SERVICE_SCHEMA,
        SERVICE_CREATE_OR_UPDATE_USER: USER_SERVICE_SCHEMA,
        SERVICE_SET_PIN: SET_PIN_SCHEMA,
        SERVICE_ACTIVATE_USER: USER_ID_SCHEMA,
        SERVICE_DEACTIVATE_USER: USER_ID_SCHEMA,
        SERVICE_DELETE_CREDENTIAL: DELETE_CREDENTIAL_SCHEMA,
        SERVICE_DELETE_USER: USER_ID_SCHEMA,
        SERVICE_CREATE_TEMPORARY_USER: USER_SERVICE_SCHEMA,
        SERVICE_EXTEND_TEMPORARY_USER: EXTEND_TEMPORARY_SCHEMA,
        SERVICE_EXPIRE_USER_NOW: USER_ID_SCHEMA,
        SERVICE_RECONCILE_SCHEDULES: BASE_SERVICE_SCHEMA,
        SERVICE_EXPORT_METADATA: BASE_SERVICE_SCHEMA,
        SERVICE_IMPORT_METADATA: IMPORT_SCHEMA,
    }

    response_services = {
        SERVICE_REFRESH_CAPABILITIES,
        SERVICE_REFRESH_USERS,
        SERVICE_CREATE_OR_UPDATE_USER,
        SERVICE_SET_PIN,
        SERVICE_CREATE_TEMPORARY_USER,
        SERVICE_EXPORT_METADATA,
        SERVICE_IMPORT_METADATA,
    }

    for service, schema in service_schemas.items():
        hass.services.async_register(
            DOMAIN,
            service,
            handle_service,
            schema=schema,
            supports_response=SupportsResponse.OPTIONAL
            if service in response_services
            else SupportsResponse.NONE,
        )
