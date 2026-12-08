"""Coordinator and action layer for Kwikset Lock Manager."""

from __future__ import annotations

import asyncio
import logging
from copy import deepcopy
from datetime import datetime, timezone
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import ATTR_ENTITY_ID
from homeassistant.core import Event, HomeAssistant, callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import entity_registry as er

from .const import (
    ATTR_ACTIVE,
    ATTR_ALLOWED_DAYS,
    ATTR_ALLOWED_END_TIME,
    ATTR_ALLOWED_START_TIME,
    ATTR_CATEGORY,
    ATTR_CONFIRM_PIN,
    ATTR_CREDENTIAL_RULE,
    ATTR_CREDENTIAL_SLOT,
    ATTR_DISPLAY_NAME,
    ATTR_END_DATETIME,
    ATTR_EXPIRATION_BEHAVIOR,
    ATTR_NOTES,
    ATTR_PIN,
    ATTR_SCHEDULE_TYPE,
    ATTR_START_DATETIME,
    ATTR_USER_ID,
    ATTR_USER_TYPE,
    CATEGORY_EMERGENCY,
    CATEGORY_OTHER,
    CATEGORY_TEMPORARY_GUEST,
    CONF_BATTERY_ENTITY_ID,
    CONF_DOOR_SENSOR_ENTITY_ID,
    CONF_LOCK_ENTITY_ID,
    CONF_NOTIFY_SERVICE,
    CREDENTIAL_RULE_SINGLE,
    CREDENTIAL_TYPE_PIN_CODE,
    DEFAULT_BATTERY_ENTITY_ID,
    DEFAULT_KWIKSET_918_CAPABILITIES,
    DEFAULT_LOCK_ENTITY_ID,
    DEFAULT_SETTINGS,
    DOMAIN,
    EXPIRATION_DEACTIVATE,
    EXPIRATION_DELETE_CREDENTIAL,
    EXPIRATION_DELETE_USER,
    MAX_AUDIT_EVENTS,
    MAX_SCHEDULE_FAILURES,
    PIN_STATUS_NEEDS_SYNC,
    PIN_STATUS_NOT_SET,
    PIN_STATUS_SET,
    SCHEDULE_DISABLED,
    SCHEDULE_ONE_TIME,
    SCHEDULE_PERMANENT,
    SCHEDULE_CONTRACTOR,
    SCHEDULE_STATUS_EXPIRED,
    SCHEDULE_TEMPORARY,
    STORAGE_MODE_COMBINED,
    STORAGE_MODE_SPLIT,
    STORAGE_MODE_UNKNOWN,
    USER_TYPE_GENERAL,
    USER_TYPE_NON_ACCESS,
    VERSION,
    ZWAVE_DELETE_CREDENTIAL,
    ZWAVE_DELETE_USER,
    ZWAVE_DOMAIN,
    ZWAVE_GET_CREDENTIAL_CAPABILITIES,
    ZWAVE_GET_USERS,
    VERIFY_ATTEMPTS,
    VERIFY_DELAY_SECONDS,
    ZWAVE_CLEAR_LOCK_USERCODE,
    ZWAVE_GET_LOCK_USERCODE,
    ZWAVE_INVOKE_CC_API,
    ZWAVE_SET_CREDENTIAL,
    ZWAVE_SET_LOCK_USERCODE,
    ZWAVE_SET_USER,
    ZWAVE_USER_CODE_COMMAND_CLASS,
)
from .models import (
    LockManagerValidationError,
    contains_plaintext_secret,
    default_user_metadata,
    event_label,
    extract_user_id_from_event,
    is_duplicate_code_event,
    is_jammed_event,
    is_keypad_unlock_event,
    normalize_capabilities,
    normalize_users_response,
    now_iso,
    pin_limits,
    reconcile_metadata_with_lock_users,
    sanitize_for_storage,
    schedule_status,
    schedule_retries_exhausted,
    scheduled_action,
    set_local_timezone,
    validate_credential_slot,
    validate_pin,
    validate_user_id,
)
from .scheduler import async_start_reconcile_timer
from .storage import KwiksetLockManagerStore, export_safe_metadata

_LOGGER = logging.getLogger(__name__)

# Service-data keys that carry PIN material; errors from calls containing them
# are never echoed to the UI or audit log.
_SECRET_SERVICE_KEYS = {"credential_data", "usercode", "parameters"}


class KwiksetLockManager:
    """Manage one Z-Wave JS lock and its local metadata."""

    def __init__(
        self,
        hass: HomeAssistant,
        entry: ConfigEntry,
        store: KwiksetLockManagerStore,
    ) -> None:
        """Initialize the manager."""

        self.hass = hass
        self.entry = entry
        self.store = store
        self.data: dict[str, Any] = {}
        self._unsubscribers: list[Any] = []
        self._scheduler_unsubscribe: Any | None = None
        self._lock = asyncio.Lock()
        self._lock_device_id: str | None = None

    @property
    def lock_entity_id(self) -> str:
        """Return the configured lock entity."""

        return (
            self.entry.options.get(CONF_LOCK_ENTITY_ID)
            or self.entry.data.get(CONF_LOCK_ENTITY_ID)
            or DEFAULT_LOCK_ENTITY_ID
        )

    @property
    def battery_entity_id(self) -> str | None:
        """Return the configured battery entity."""

        return (
            self.entry.options.get(CONF_BATTERY_ENTITY_ID)
            or self.entry.data.get(CONF_BATTERY_ENTITY_ID)
            or DEFAULT_BATTERY_ENTITY_ID
        )

    @property
    def door_sensor_entity_id(self) -> str | None:
        """Return the configured door/contact sensor entity."""

        return self.entry.options.get(CONF_DOOR_SENSOR_ENTITY_ID) or self.entry.data.get(
            CONF_DOOR_SENSOR_ENTITY_ID
        )

    @property
    def notify_service(self) -> str | None:
        """Return the optional notify service."""

        return self.entry.options.get(CONF_NOTIFY_SERVICE) or self.entry.data.get(CONF_NOTIFY_SERVICE)

    @property
    def settings(self) -> dict[str, Any]:
        """Return merged settings."""

        settings = deepcopy(DEFAULT_SETTINGS)
        settings.update(self.data.get("settings") or {})
        return settings

    async def async_initialize(self) -> None:
        """Load state, attempt an initial refresh, and start listeners."""

        self.data = await self.store.async_load()
        set_local_timezone(self.hass.config.time_zone)
        self._migrate_storage_mode()
        self._resolve_lock_device_id()
        self._start_event_listener()
        self._start_scheduler()
        await self._best_effort_refresh()

    async def async_unload(self) -> None:
        """Unload listeners."""

        for unsubscribe in self._unsubscribers:
            unsubscribe()
        if self._scheduler_unsubscribe:
            self._scheduler_unsubscribe()
            self._scheduler_unsubscribe = None
        self._unsubscribers.clear()

    def _migrate_storage_mode(self) -> None:
        """Detect combined-storage locks from earlier ZW0322 failures (v0.1.x data)."""

        self.data.setdefault("storage_mode", STORAGE_MODE_UNKNOWN)
        if self.data["storage_mode"] != STORAGE_MODE_UNKNOWN:
            return
        for entry in self.data.get("audit_log", []):
            if entry.get("action") in ("combined_user_code_attempt", "combined_user_code_set") or (
                entry.get("action") == "set_user_failed" and self._requires_combined_user_code(entry.get("message", ""))
            ):
                self.data["storage_mode"] = STORAGE_MODE_COMBINED
                return

    @property
    def storage_mode(self) -> str:
        """Return how the lock stores users and PINs."""

        return self.data.get("storage_mode") or STORAGE_MODE_UNKNOWN

    def _is_combined_lock(self) -> bool:
        return self.storage_mode == STORAGE_MODE_COMBINED

    async def _set_storage_mode(self, mode: str) -> None:
        if self.storage_mode == mode:
            return
        async with self._lock:
            self.data["storage_mode"] = mode
            self._add_audit("storage_mode", f"Lock storage mode detected: {mode}", {"storage_mode": mode})
            await self.store.async_save(self.data)

    async def _best_effort_refresh(self) -> None:
        """Refresh capabilities and users without failing setup."""

        for refresh in (self.async_refresh_capabilities, self.async_refresh_users):
            try:
                await refresh(silent=True)
            except Exception as err:  # noqa: BLE001 - setup should survive an asleep lock
                _LOGGER.debug("Initial Kwikset lock refresh failed: %s", err)

    def _start_scheduler(self) -> None:
        """Start periodic schedule reconciliation."""

        if self._scheduler_unsubscribe:
            self._scheduler_unsubscribe()
        interval = int(self.settings.get("schedule_reconcile_interval_seconds", 300))
        self._scheduler_unsubscribe = async_start_reconcile_timer(
            self.hass,
            interval,
            self.async_reconcile_schedules,
        )
        self.hass.async_create_task(self.async_reconcile_schedules())

    def _start_event_listener(self) -> None:
        """Listen for lock notification events."""

        unsubscribe = self.hass.bus.async_listen("zwave_js_notification", self._handle_zwave_event)
        self._unsubscribers.append(unsubscribe)

    def _resolve_lock_device_id(self) -> None:
        """Resolve the Z-Wave device ID for filtering notification events."""

        registry = er.async_get(self.hass)
        entity = registry.async_get(self.lock_entity_id)
        self._lock_device_id = entity.device_id if entity else None

    @callback
    def _handle_zwave_event(self, event: Event) -> None:
        """Schedule async processing for a Z-Wave notification event."""

        self.hass.async_create_task(self.async_handle_zwave_event(event.data))

    def _event_matches_lock(self, event_data: dict[str, Any]) -> bool:
        """Return True if a Z-Wave event belongs to this lock."""

        event_device_id = event_data.get("device_id")
        if self._lock_device_id and event_device_id:
            return event_device_id == self._lock_device_id
        return event_data.get(ATTR_ENTITY_ID) == self.lock_entity_id

    async def async_handle_zwave_event(self, event_data: dict[str, Any]) -> None:
        """Update audit metadata from a Z-Wave notification event."""

        if not self._event_matches_lock(event_data):
            return

        timestamp = now_iso()
        user_id = extract_user_id_from_event(event_data)
        label = event_label(event_data) or "Z-Wave lock event"
        mapped_name = None

        async with self._lock:
            users = self.data.setdefault("users", {})
            user = users.get(str(user_id)) if user_id else None
            if user:
                mapped_name = user.get("display_name")
                user["last_lock_event"] = label
                user["updated_at"] = timestamp
                if is_keypad_unlock_event(event_data):
                    user["last_used_at"] = timestamp
                    if user.get("schedule_type") == SCHEDULE_ONE_TIME:
                        user["one_time_used"] = True
            self.data["last_keypad_event"] = {
                "timestamp": timestamp,
                "event_label": label,
                "user_id": user_id,
                "display_name": mapped_name,
            }
            self._add_audit(
                "lock_event",
                label,
                {
                    "user_id": user_id,
                    "display_name": mapped_name,
                    "raw": sanitize_for_storage(event_data),
                },
            )
            await self.store.async_save(self.data)

        if is_duplicate_code_event(event_data):
            await self._handle_duplicate_code_event(user_id, label)
            return
        if user_id and not mapped_name:
            await self._notify("Unknown lock user", f"Lock event from unmapped user ID {user_id}: {label}", critical=True)
        if mapped_name and is_keypad_unlock_event(event_data):
            await self._notify("Lock keypad used", f"{mapped_name} used the keypad")
        if mapped_name and user and user.get("category") == CATEGORY_EMERGENCY:
            await self._notify("Emergency code used", f"{mapped_name} used the lock", critical=True)
        if is_jammed_event(event_data):
            await self._notify("Lock jammed", label, critical=True)

        if user_id:
            stored = self.data.get("users", {}).get(str(user_id))
            if stored and stored.get("one_time_used"):
                await self.async_expire_user_now(user_id)

    async def _handle_duplicate_code_event(self, user_id: int | None, label: str) -> None:
        """Flag a user whose new PIN the lock rejected as a duplicate."""

        timestamp = now_iso()
        async with self._lock:
            user = self.data.get("users", {}).get(str(user_id)) if user_id else None
            if user:
                user["needs_attention"] = True
                user["pin_status"] = PIN_STATUS_NEEDS_SYNC
                user["last_schedule_error"] = "Lock rejected the PIN as a duplicate of an existing code"
                user["updated_at"] = timestamp
                user["schedule_status"] = schedule_status(user)
            self._add_audit("duplicate_code_rejected", label, {"user_id": user_id})
            await self.store.async_save(self.data)
        who = (user or {}).get("display_name") or (f"user {user_id}" if user_id else "a user")
        await self._notify(
            "Lock rejected duplicate PIN",
            f"The lock refused the new PIN for {who} because it matches an existing code. Choose a different PIN.",
            critical=True,
        )

    async def async_get_data(self) -> dict[str, Any]:
        """Return safe state for the frontend."""

        lock_state = self.hass.states.get(self.lock_entity_id)
        battery_state = self.hass.states.get(self.battery_entity_id) if self.battery_entity_id else None
        door_state = self.hass.states.get(self.door_sensor_entity_id) if self.door_sensor_entity_id else None
        users = sorted(
            (sanitize_for_storage(user) for user in self.data.get("users", {}).values()),
            key=lambda item: item.get("user_id", 0),
        )
        stats = self._stats(users)
        return {
            "integration_version": VERSION,
            "config_entry_id": self.entry.entry_id,
            "storage_mode": self.storage_mode,
            "config": {
                "lock_entity_id": self.lock_entity_id,
                "battery_entity_id": self.battery_entity_id,
                "door_sensor_entity_id": self.door_sensor_entity_id,
                "notify_service": self.notify_service,
            },
            "settings": self.settings,
            "lock_state": {
                "state": lock_state.state if lock_state else "unavailable",
                "name": lock_state.name if lock_state else self.lock_entity_id,
                "entity_id": self.lock_entity_id,
                "battery": battery_state.state if battery_state else None,
                "door": door_state.state if door_state else None,
            },
            "capabilities": sanitize_for_storage(self.data.get("capabilities")),
            "users": users,
            "last_users": sanitize_for_storage(self.data.get("last_users")),
            "audit_log": sanitize_for_storage(self.data.get("audit_log", [])[-MAX_AUDIT_EVENTS:]),
            "last_capability_refresh_at": self.data.get("last_capability_refresh_at"),
            "last_user_refresh_at": self.data.get("last_user_refresh_at"),
            "last_schedule_reconcile_at": self.data.get("last_schedule_reconcile_at"),
            "last_keypad_event": sanitize_for_storage(self.data.get("last_keypad_event")),
            "stats": stats,
        }

    async def async_refresh_capabilities(self, silent: bool = False) -> dict[str, Any]:
        """Refresh credential capabilities from Z-Wave JS."""

        response = await self._call_zwave(ZWAVE_GET_CREDENTIAL_CAPABILITIES, return_response=True)
        capabilities = normalize_capabilities(response, self.lock_entity_id)
        timestamp = now_iso()
        async with self._lock:
            self.data["capabilities"] = capabilities
            self.data["last_capability_refresh_at"] = timestamp
            if not silent:
                self._add_audit("refresh_capabilities", "Refreshed lock capabilities", {})
            await self.store.async_save(self.data)
        return capabilities

    async def async_refresh_users(self, silent: bool = False) -> dict[str, Any]:
        """Refresh users from Z-Wave JS and reconcile local metadata."""

        response = await self._call_zwave(ZWAVE_GET_USERS, return_response=True)
        users_response = normalize_users_response(response, self.lock_entity_id)
        timestamp = now_iso()
        async with self._lock:
            self.data["last_users"] = users_response
            self.data["users"] = reconcile_metadata_with_lock_users(
                self.data.get("users", {}),
                users_response,
                timestamp,
            )
            self.data["last_user_refresh_at"] = timestamp
            if not silent:
                self._add_audit("refresh_users", "Refreshed lock users", {})
            await self.store.async_save(self.data)
        return users_response

    async def async_create_or_update_user(self, payload: dict[str, Any]) -> dict[str, Any]:
        """Create or update a user and optionally set a PIN credential."""

        capabilities = self._capabilities()
        max_users = int(capabilities.get("max_users", 250))
        user_id = payload.get(ATTR_USER_ID) or self._assign_user_id(payload)
        user_id = validate_user_id(user_id, max_users)
        pin = payload.get(ATTR_PIN) or None
        confirm_pin = payload.get(ATTR_CONFIRM_PIN)
        if pin:
            if confirm_pin is not None and pin != confirm_pin:
                raise LockManagerValidationError("PIN and confirmation must match")
            pin = validate_pin(pin, capabilities)

        user_type = payload.get(ATTR_USER_TYPE) or USER_TYPE_GENERAL
        if user_type not in capabilities.get("supported_user_types", []):
            raise LockManagerValidationError(f"User type {user_type} is not supported by this lock")
        credential_rule = payload.get(ATTR_CREDENTIAL_RULE) or CREDENTIAL_RULE_SINGLE
        if credential_rule not in capabilities.get("supported_credential_rules", []):
            raise LockManagerValidationError(f"Credential rule {credential_rule} is not supported by this lock")

        schedule_type = payload.get(ATTR_SCHEDULE_TYPE) or SCHEDULE_PERMANENT
        active = bool(payload.get(ATTR_ACTIVE, True))
        if schedule_type == SCHEDULE_DISABLED:
            active = False
        start_in_future = False
        if schedule_type in (SCHEDULE_TEMPORARY, SCHEDULE_ONE_TIME, SCHEDULE_CONTRACTOR) and payload.get(ATTR_START_DATETIME):
            start = datetime.fromisoformat(str(payload[ATTR_START_DATETIME]).replace("Z", "+00:00"))
            if start.tzinfo is None:
                start = start.replace(tzinfo=timezone.utc)
            if start.astimezone(timezone.utc) > datetime.now(timezone.utc):
                active = False
                start_in_future = True
        end_value = payload.get(ATTR_END_DATETIME)
        if end_value:
            end = datetime.fromisoformat(str(end_value).replace("Z", "+00:00"))
            if end.tzinfo is None:
                end = end.replace(tzinfo=timezone.utc)
            if end.astimezone(timezone.utc) <= datetime.now(timezone.utc):
                raise LockManagerValidationError("End datetime is already in the past")

        display_name = str(payload.get(ATTR_DISPLAY_NAME) or f"User {user_id}").strip()
        stored = self.data.get("users", {}).get(str(user_id), {})
        present_on_lock = bool(stored.get("lock_user_present"))

        if self._is_combined_lock():
            self._validate_combined_request(schedule_type, active, start_in_future)
            if not pin and not present_on_lock:
                raise LockManagerValidationError(
                    "This lock stores users and PINs together. Enter a PIN to add this user to the lock."
                )

        if pin:
            await self._check_duplicate_pin(pin, exclude_slot=user_id)

        user_data: dict[str, Any] = {
            "user_id": user_id,
            "user_type": user_type,
            "credential_rule": credential_rule,
            "active": active,
        }
        max_name_length = int(capabilities.get("max_user_name_length") or 0)
        if max_name_length > 0:
            user_data["user_name"] = display_name[:max_name_length]

        async with self._lock:
            self._add_audit(
                "create_or_update_requested",
                f"Create/update requested for user {user_id}",
                {"user_id": user_id, "display_name": display_name, "has_pin": bool(pin)},
            )
            await self.store.async_save(self.data)

        combined_user_code_used = False
        credential_slot: int | None = None
        if self._is_combined_lock():
            if pin:
                assigned_user_id = await self._set_user_code_combined(user_id, pin)
                combined_user_code_used = True
                credential_slot = assigned_user_id
            else:
                # Metadata-only edit (name, notes, category) of a user already on
                # the lock. Nothing on the lock changes, so no Z-Wave write.
                assigned_user_id = user_id
                credential_slot = stored.get("credential_slot") or user_id
        else:
            try:
                user_response = await self._set_user_with_fallback(user_data, allow_omit_active=active)
                assigned_user_id = int(self._response_field(user_response, "user_id", user_id))
                await self._set_storage_mode(STORAGE_MODE_SPLIT)
            except HomeAssistantError as err:
                if not self._requires_combined_user_code(err):
                    raise
                await self._set_storage_mode(STORAGE_MODE_COMBINED)
                self._validate_combined_request(schedule_type, active, start_in_future)
                if not pin:
                    raise LockManagerValidationError(
                        "This lock stores users and PINs together. Enter a PIN to add this user to the lock."
                    ) from err
                assigned_user_id = await self._set_user_code_combined(user_id, pin)
                combined_user_code_used = True
                credential_slot = assigned_user_id

        if not combined_user_code_used:
            requested_slot = payload.get(ATTR_CREDENTIAL_SLOT)
            if requested_slot not in ("", None):
                credential_slot = validate_credential_slot(requested_slot, self._max_pin_slots(capabilities))
            if pin:
                if credential_slot is None:
                    credential_slot = validate_credential_slot(assigned_user_id, self._max_pin_slots(capabilities))
                credential_response = await self._call_zwave(
                    ZWAVE_SET_CREDENTIAL,
                    {
                        "user_id": assigned_user_id,
                        "credential_type": CREDENTIAL_TYPE_PIN_CODE,
                        "credential_data": pin,
                        "credential_slot": credential_slot,
                    },
                    return_response=True,
                )
                assigned_slot = self._response_field(credential_response, "credential_slot", credential_slot)
                credential_slot = int(assigned_slot) if assigned_slot is not None else None

        timestamp = now_iso()
        async with self._lock:
            existing = default_user_metadata(assigned_user_id, timestamp)
            existing.update(self.data.setdefault("users", {}).get(str(assigned_user_id), {}))
            existing.update(
                {
                    "user_id": assigned_user_id,
                    "display_name": display_name,
                    "category": payload.get(ATTR_CATEGORY) or existing.get("category") or CATEGORY_OTHER,
                    "user_type": user_type,
                    "credential_rule": credential_rule,
                    "active": active,
                    "credential_slot": credential_slot or existing.get("credential_slot"),
                    "pin_status": PIN_STATUS_SET if pin else existing.get("pin_status", PIN_STATUS_NOT_SET),
                    "schedule_type": schedule_type,
                    "start_datetime": payload.get(ATTR_START_DATETIME) or None,
                    "end_datetime": payload.get(ATTR_END_DATETIME) or None,
                    "allowed_days": payload.get(ATTR_ALLOWED_DAYS) or [],
                    "allowed_start_time": payload.get(ATTR_ALLOWED_START_TIME) or None,
                    "allowed_end_time": payload.get(ATTR_ALLOWED_END_TIME) or None,
                    "expiration_behavior": payload.get(ATTR_EXPIRATION_BEHAVIOR)
                    or existing.get("expiration_behavior")
                    or self.settings.get("default_expiration_behavior")
                    or EXPIRATION_DEACTIVATE,
                    "notes": payload.get(ATTR_NOTES) or "",
                    "updated_at": timestamp,
                    "needs_attention": False,
                    "schedule_failures": 0,
                    "last_schedule_error": None,
                }
            )
            existing.pop("one_time_used", None)
            existing["schedule_status"] = schedule_status(existing)
            if contains_plaintext_secret(existing):
                raise HomeAssistantError("Refusing to store credential material")
            self.data["users"][str(assigned_user_id)] = sanitize_for_storage(existing)
            self._add_audit(
                "create_or_update_user",
                f"Updated user {assigned_user_id}" + (" (verified on lock)" if combined_user_code_used else ""),
                {"user_id": assigned_user_id, "display_name": display_name},
            )
            await self.store.async_save(self.data)

        # The lock, not this metadata, decides lock_user_present / pin_status.
        await self.async_refresh_users(silent=True)
        return {"user_id": assigned_user_id, "credential_slot": credential_slot}

    def _validate_combined_request(self, schedule_type: str, active: bool, start_in_future: bool) -> None:
        """Reject requests a combined-storage lock cannot carry out safely."""

        if start_in_future:
            raise LockManagerValidationError(
                "This lock cannot hold a PIN that is not yet valid: any PIN written now works "
                "immediately. Create this user when access should begin."
            )
        if schedule_type == SCHEDULE_CONTRACTOR:
            raise LockManagerValidationError(
                "Day/time windows need the lock to re-enable a user later, which this lock cannot "
                "do without the PIN. Use a temporary date range instead."
            )
        if not active:
            raise LockManagerValidationError(
                "This lock cannot store an inactive user. Save the user as active, or leave them off the lock."
            )

    async def async_set_pin(
        self,
        user_id: int,
        pin: str,
        confirm_pin: str | None = None,
        credential_slot: int | None = None,
    ) -> dict[str, Any]:
        """Set or replace a PIN credential."""

        if confirm_pin is not None and pin != confirm_pin:
            raise LockManagerValidationError("PIN and confirmation must match")
        clean_pin = validate_pin(pin, self._capabilities())
        user_id = validate_user_id(user_id, int(self._capabilities().get("max_users", 250)))
        await self._check_duplicate_pin(clean_pin, exclude_slot=user_id)

        if self._is_combined_lock():
            # Slot == user on these locks; writing the PIN (re)creates the user active.
            assigned_slot = await self._set_user_code_combined(user_id, clean_pin)
            await self._record_pin_set(user_id, assigned_slot, active=True)
            return {"user_id": user_id, "credential_slot": assigned_slot}
        if credential_slot in ("", None):
            credential_slot = self.data.get("users", {}).get(str(user_id), {}).get("credential_slot")
        if credential_slot in ("", None):
            credential_slot = user_id
        if credential_slot:
            credential_slot = validate_credential_slot(credential_slot, self._max_pin_slots(self._capabilities()))

        service_data: dict[str, Any] = {
            "user_id": user_id,
            "credential_type": CREDENTIAL_TYPE_PIN_CODE,
            "credential_data": clean_pin,
        }
        if credential_slot:
            service_data["credential_slot"] = credential_slot
        try:
            response = await self._call_zwave(ZWAVE_SET_CREDENTIAL, service_data, return_response=True)
        except HomeAssistantError as err:
            if not self._requires_combined_user_code(err):
                raise
            await self._set_storage_mode(STORAGE_MODE_COMBINED)
            assigned_slot = await self._set_user_code_combined(user_id, clean_pin)
            await self._record_pin_set(user_id, assigned_slot, active=True)
            return {"user_id": user_id, "credential_slot": assigned_slot}
        response_slot = self._response_field(response, "credential_slot", credential_slot)
        assigned_slot = int(response_slot) if response_slot is not None else credential_slot
        if assigned_slot is None:
            raise HomeAssistantError("Z-Wave JS did not return a credential slot")
        await self._record_pin_set(user_id, assigned_slot, active=None)
        return {"user_id": user_id, "credential_slot": assigned_slot}

    async def _record_pin_set(self, user_id: int, slot: int, active: bool | None) -> None:
        """Record a successful PIN write and clear failure state."""

        timestamp = now_iso()
        async with self._lock:
            user = self.data.setdefault("users", {}).setdefault(str(user_id), default_user_metadata(user_id, timestamp))
            user["credential_slot"] = slot
            user["pin_status"] = PIN_STATUS_SET
            if active is not None:
                user["active"] = active
            user["updated_at"] = timestamp
            user["needs_attention"] = False
            user["schedule_failures"] = 0
            user["last_schedule_error"] = None
            user.pop("one_time_used", None)
            if user.get("schedule_status") == SCHEDULE_STATUS_EXPIRED:
                user["schedule_type"] = SCHEDULE_PERMANENT
            user["schedule_status"] = schedule_status(user)
            self._add_audit("set_pin", f"Set PIN for user {user_id}", {"user_id": user_id})
            await self.store.async_save(self.data)
        await self.async_refresh_users(silent=True)

    async def async_activate_user(self, user_id: int) -> None:
        """Activate a user on the lock."""

        await self._set_user_active(user_id, True, "activate_user")

    async def async_deactivate_user(self, user_id: int) -> None:
        """Deactivate a user on the lock."""

        await self._set_user_active(user_id, False, "deactivate_user")

    async def async_delete_credential(
        self,
        user_id: int,
        credential_slot: int | None = None,
        *,
        enforce_destructive_gate: bool = True,
    ) -> None:
        """Delete one PIN credential from the lock.

        The destructive-actions gate applies to manual deletes only. Expiration
        is a revocation (the safe direction) and must never be blocked by it.
        """

        if enforce_destructive_gate:
            self._require_destructive_enabled()
        user_id = validate_user_id(user_id, int(self._capabilities().get("max_users", 250)))
        stored = self.data.get("users", {}).get(str(user_id), {})
        slot = credential_slot or stored.get("credential_slot")
        if not slot and self._is_combined_lock():
            slot = user_id
        if not slot:
            raise LockManagerValidationError("Credential slot is required")
        slot = validate_credential_slot(slot, self._max_pin_slots(self._capabilities()))
        if self._is_combined_lock():
            await self._clear_user_code(slot)
        else:
            await self._call_zwave(
                ZWAVE_DELETE_CREDENTIAL,
                {
                    "user_id": user_id,
                    "credential_type": CREDENTIAL_TYPE_PIN_CODE,
                    "credential_slot": slot,
                },
            )
        timestamp = now_iso()
        async with self._lock:
            user = self.data.setdefault("users", {}).setdefault(str(user_id), default_user_metadata(user_id, timestamp))
            user["credential_slot"] = None
            user["pin_status"] = PIN_STATUS_NOT_SET
            user["needs_attention"] = False
            user["updated_at"] = timestamp
            if self._is_combined_lock():
                user["active"] = False
                user["lock_user_present"] = False
            self._add_audit("delete_credential", f"Deleted credential for user {user_id}", {"user_id": user_id})
            await self.store.async_save(self.data)
        await self.async_refresh_users(silent=True)

    async def async_delete_user(self, user_id: int, *, enforce_destructive_gate: bool = True) -> None:
        """Delete a user and their credentials from the lock."""

        if enforce_destructive_gate:
            self._require_destructive_enabled()
        user_id = validate_user_id(user_id, int(self._capabilities().get("max_users", 250)))
        try:
            await self._call_zwave(ZWAVE_DELETE_USER, {"user_id": user_id})
        except HomeAssistantError:
            # Legacy User Code locks: clearing the slot removes the user.
            await self._clear_user_code(user_id)
        async with self._lock:
            self.data.setdefault("users", {}).pop(str(user_id), None)
            self._add_audit("delete_user", f"Deleted user {user_id}", {"user_id": user_id})
            await self.store.async_save(self.data)
        await self.async_refresh_users(silent=True)

    async def async_create_temporary_user(self, payload: dict[str, Any]) -> dict[str, Any]:
        """Create a temporary date-range user."""

        payload = dict(payload)
        payload.setdefault(ATTR_CATEGORY, CATEGORY_TEMPORARY_GUEST)
        payload.setdefault(ATTR_SCHEDULE_TYPE, SCHEDULE_TEMPORARY)
        payload.setdefault(ATTR_EXPIRATION_BEHAVIOR, self.settings.get("default_expiration_behavior", EXPIRATION_DEACTIVATE))
        return await self.async_create_or_update_user(payload)

    async def async_extend_temporary_user(self, user_id: int, end_datetime: str) -> None:
        """Extend a temporary user's end datetime."""

        user_id = validate_user_id(user_id, int(self._capabilities().get("max_users", 250)))
        timestamp = now_iso()
        async with self._lock:
            user = self.data.setdefault("users", {}).setdefault(str(user_id), default_user_metadata(user_id, timestamp))
            user["end_datetime"] = end_datetime
            user["schedule_type"] = user.get("schedule_type") or SCHEDULE_TEMPORARY
            user["updated_at"] = timestamp
            user["schedule_status"] = schedule_status(user)
            self._add_audit("extend_temporary_user", f"Extended user {user_id}", {"user_id": user_id})
            await self.store.async_save(self.data)
        await self.async_reconcile_schedules()

    async def async_expire_user_now(self, user_id: int) -> None:
        """Immediately apply a user's expiration behavior."""

        user_id = validate_user_id(user_id, int(self._capabilities().get("max_users", 250)))
        stored = self.data.get("users", {}).get(str(user_id), {})
        behavior = stored.get("expiration_behavior") or EXPIRATION_DEACTIVATE
        await self._expire_user(user_id, behavior)

    async def async_reconcile_schedules(self) -> None:
        """Reconcile Home Assistant-enforced schedules."""

        try:
            await self.async_refresh_users(silent=True)
        except Exception as err:  # noqa: BLE001
            _LOGGER.debug("Skipping schedule reconciliation after user refresh failed: %s", err)

        users = list(self.data.get("users", {}).values())
        for user in users:
            user_id = user.get("user_id")
            if schedule_retries_exhausted(user):
                continue  # Waiting for a person to act; don't keep hitting the lock.
            action = scheduled_action(user)
            if action == "none":
                continue
            try:
                if action == "expire":
                    await self._expire_user(user_id, user.get("expiration_behavior") or EXPIRATION_DEACTIVATE)
                elif self._is_combined_lock() and not user.get("lock_user_present"):
                    # Nothing on the lock to deactivate; activation needs the PIN.
                    if action == "activate":
                        await self._mark_needs_attention(
                            user_id,
                            "Lock cannot re-enable this user without the PIN. Use Set PIN to restore access.",
                            exhaust=True,
                        )
                elif action == "activate":
                    await self._set_user_active(user_id, True, "scheduled_activate")
                    await self._notify("Temporary lock user activated", f"{user.get('display_name')} is now active")
                elif action == "deactivate":
                    await self._set_user_active(user_id, False, "scheduled_deactivate")
            except Exception as err:  # noqa: BLE001
                await self._mark_needs_attention(user_id, f"Scheduled {action} failed: {err}")
                if action in ("expire", "deactivate"):
                    await self._notify(
                        "Lock access NOT revoked",
                        f"{user.get('display_name') or f'User {user_id}'} should have lost access but the "
                        f"lock write failed: {err}. Remove the code manually.",
                        critical=True,
                    )

        async with self._lock:
            self.data["last_schedule_reconcile_at"] = now_iso()
            for user in self.data.get("users", {}).values():
                user["schedule_status"] = schedule_status(user)
            await self.store.async_save(self.data)

    async def async_export_metadata(self) -> dict[str, Any]:
        """Return safe metadata for download or backup."""

        return export_safe_metadata(self.data)

    async def async_import_metadata(self, metadata: dict[str, Any]) -> dict[str, Any]:
        """Import safe metadata."""

        incoming = metadata.get("data") if metadata.get("format") == "kwikset_lock_manager_metadata" else metadata
        clean = sanitize_for_storage(incoming or {})
        if contains_plaintext_secret(clean):
            raise HomeAssistantError("Imported metadata contains credential material")
        async with self._lock:
            users = clean.get("users")
            if isinstance(users, dict):
                self.data["users"] = users
            settings = clean.get("settings")
            if isinstance(settings, dict):
                merged = deepcopy(DEFAULT_SETTINGS)
                merged.update(settings)
                self.data["settings"] = merged
            self._add_audit("import_metadata", "Imported metadata", {})
            await self.store.async_save(self.data)
        await self.async_refresh_users(silent=True)
        return await self.async_get_data()

    async def async_update_settings(self, settings: dict[str, Any]) -> dict[str, Any]:
        """Update local manager settings."""

        clean = deepcopy(self.settings)
        range_keys = {
            "permanent_user_range",
            "emergency_user_range",
            "temporary_user_range",
            "advanced_user_range",
        }
        for key, value in settings.items():
            if key in range_keys:
                clean[key] = self._coerce_range(value, clean[key])
            elif key == "default_pin_length":
                clean[key] = min(10, max(4, int(value)))
            elif key in {"auto_refresh_interval_seconds", "schedule_reconcile_interval_seconds"}:
                clean[key] = max(60, int(value))
            elif key in {
                "notifications_enabled",
                "audit_log_enabled",
                "advanced_fallback_enabled",
                "destructive_actions_enabled",
            }:
                clean[key] = bool(value)
            elif key == "default_expiration_behavior":
                clean[key] = str(value)

        async with self._lock:
            self.data["settings"] = clean
            self._add_audit("update_settings", "Updated local settings", {})
            await self.store.async_save(self.data)
        self._start_scheduler()
        return await self.async_get_data()

    async def _set_user_active(self, user_id: int, active: bool, audit_action: str) -> None:
        """Set the active flag on a lock user."""

        user_id = validate_user_id(user_id, int(self._capabilities().get("max_users", 250)))
        if self._is_combined_lock():
            await self._set_user_active_combined(user_id, active, audit_action)
            return
        stored = self.data.get("users", {}).get(str(user_id), {})
        user_type = stored.get("user_type") or USER_TYPE_GENERAL
        credential_rule = stored.get("credential_rule") or CREDENTIAL_RULE_SINGLE
        try:
            await self._set_user_with_fallback(
                {
                    "user_id": user_id,
                    "user_type": user_type,
                    "credential_rule": credential_rule,
                    "active": active,
                },
                allow_omit_active=False,
            )
        except HomeAssistantError as err:
            if not self._requires_combined_user_code(err):
                raise
            await self._set_storage_mode(STORAGE_MODE_COMBINED)
            await self._set_user_active_combined(user_id, active, audit_action)
            return
        timestamp = now_iso()
        async with self._lock:
            user = self.data.setdefault("users", {}).setdefault(str(user_id), default_user_metadata(user_id, timestamp))
            user["active"] = active
            user["lock_user_present"] = True
            user["updated_at"] = timestamp
            user["last_sync_at"] = timestamp
            user["needs_attention"] = False
            user["schedule_failures"] = 0
            user["last_schedule_error"] = None
            user["schedule_status"] = schedule_status(user)
            self._add_audit(audit_action, f"{'Activated' if active else 'Deactivated'} user {user_id}", {"user_id": user_id})
            await self.store.async_save(self.data)

    async def _set_user_active_combined(self, user_id: int, active: bool, audit_action: str) -> None:
        """Activate/deactivate on a lock that stores users and PINs together."""

        if active:
            raise HomeAssistantError(
                "This lock cannot re-enable a user without the PIN. Use Set PIN to restore access."
            )
        await self._clear_user_code(user_id)
        timestamp = now_iso()
        async with self._lock:
            user = self.data.setdefault("users", {}).setdefault(str(user_id), default_user_metadata(user_id, timestamp))
            user["active"] = False
            user["lock_user_present"] = False
            user["pin_status"] = PIN_STATUS_NOT_SET
            user["credential_slot"] = None
            user["needs_attention"] = False
            user["schedule_failures"] = 0
            user["last_schedule_error"] = None
            user["updated_at"] = timestamp
            user["schedule_status"] = schedule_status(user)
            self._add_audit(audit_action, f"Revoked code for user {user_id} (lock cannot hold inactive users)", {"user_id": user_id})
            await self.store.async_save(self.data)
        await self.async_refresh_users(silent=True)

    async def _expire_user(self, user_id: int, behavior: str) -> None:
        """Apply an expiration behavior. Never gated: expiring access is a revocation."""

        stored = self.data.get("users", {}).get(str(user_id), {})
        if self._is_combined_lock() and not stored.get("lock_user_present"):
            await self._mark_expired(user_id)
            return
        if behavior == EXPIRATION_DELETE_USER:
            await self.async_delete_user(user_id, enforce_destructive_gate=False)
            await self._notify("Temporary lock user expired", f"Deleted user {user_id}")
            return
        if behavior == EXPIRATION_DELETE_CREDENTIAL or self._is_combined_lock():
            await self.async_delete_credential(user_id, enforce_destructive_gate=False)
            await self._mark_expired(user_id)
            await self._notify("Temporary lock user expired", f"Removed the PIN for user {user_id}")
            return
        await self.async_deactivate_user(user_id)
        await self._mark_expired(user_id)
        await self._notify("Temporary lock user expired", f"Deactivated user {user_id}")

    async def _mark_expired(self, user_id: int) -> None:
        timestamp = now_iso()
        async with self._lock:
            user = self.data.get("users", {}).get(str(user_id))
            if user:
                user["schedule_status"] = SCHEDULE_STATUS_EXPIRED
                user["active"] = False
                user["needs_attention"] = False
                user["schedule_failures"] = 0
                user["last_schedule_error"] = None
                user["updated_at"] = timestamp
                user.pop("one_time_used", None)
                self._add_audit("expired", f"User {user_id} expired", {"user_id": user_id})
                await self.store.async_save(self.data)

    async def _call_zwave(
        self,
        service: str,
        service_data: dict[str, Any] | None = None,
        return_response: bool = False,
    ) -> dict[str, Any] | None:
        """Call a Z-Wave JS service/action for the configured lock."""

        try:
            return await self.hass.services.async_call(
                ZWAVE_DOMAIN,
                service,
                service_data or {},
                target={ATTR_ENTITY_ID: self.lock_entity_id},
                blocking=True,
                return_response=return_response,
            )
        except Exception as err:  # noqa: BLE001
            if return_response and self._looks_like_response_unsupported(err):
                try:
                    await self.hass.services.async_call(
                        ZWAVE_DOMAIN,
                        service,
                        service_data or {},
                        target={ATTR_ENTITY_ID: self.lock_entity_id},
                        blocking=True,
                        return_response=False,
                    )
                    return None
                except Exception as retry_err:  # noqa: BLE001
                    detail = self._safe_error_detail(service, retry_err, service_data)
                    raise HomeAssistantError(f"Z-Wave JS action {service} failed{detail}") from retry_err
            detail = self._safe_error_detail(service, err, service_data)
            raise HomeAssistantError(f"Z-Wave JS action {service} failed{detail}") from err

    async def _set_user_with_fallback(
        self,
        service_data: dict[str, Any],
        allow_omit_active: bool,
    ) -> dict[str, Any] | None:
        """Call set_user, retrying without optional fields some locks reject."""

        variants = self._set_user_variants(service_data, allow_omit_active)
        last_error: HomeAssistantError | None = None
        for index, variant in enumerate(variants):
            try:
                response = await self._call_zwave(ZWAVE_SET_USER, variant, return_response=True)
                if index:
                    self._add_audit(
                        "set_user_retry",
                        "Z-Wave JS accepted a reduced set_user payload",
                        {"user_id": variant.get("user_id"), "fields": sorted(variant)},
                    )
                return response
            except HomeAssistantError as err:
                last_error = err
        if last_error:
            async with self._lock:
                self._add_audit(
                    "set_user_failed",
                    str(last_error),
                    {
                        "user_id": service_data.get("user_id"),
                        "attempted_fields": [sorted(variant) for variant in variants],
                    },
                )
                await self.store.async_save(self.data)
            raise last_error
        return None

    async def _set_user_code_combined(self, user_id: int, pin: str) -> int:
        """Write user + PIN in one operation, then confirm the lock reports it.

        Locks that keep users and codes together (legacy User Code CC, e.g.
        Kwikset 918) reject a user without a PIN (Z-Wave JS ZW0322). Write both
        together and read the slot back, because these locks may silently drop a
        write (most often a PIN that duplicates another slot).
        """

        await self._set_storage_mode(STORAGE_MODE_COMBINED)
        writers: list[tuple[str, dict[str, Any], bool]] = [
            (
                ZWAVE_SET_USER,
                {
                    "user_id": user_id,
                    "user_type": USER_TYPE_GENERAL,
                    "active": True,
                    "credential_type": CREDENTIAL_TYPE_PIN_CODE,
                    "credential_slot": user_id,
                    "credential_data": pin,
                },
                True,
            ),
            (ZWAVE_SET_LOCK_USERCODE, {"code_slot": user_id, "usercode": pin}, False),
        ]
        errors: list[str] = []
        for service, data, wants_response in writers:
            try:
                response = await self._call_zwave(service, data, return_response=wants_response)
            except HomeAssistantError as err:
                errors.append(str(err))
                continue
            assigned = int(self._response_field(response, "user_id", user_id) or user_id)
            if assigned != user_id:
                raise HomeAssistantError(
                    f"The lock stored this user in slot {assigned} instead of {user_id}. "
                    "Refresh users and check the slot before making more changes."
                )
            if await self._verify_user_present(user_id):
                async with self._lock:
                    self._add_audit(
                        "combined_user_code_set",
                        f"User {user_id} written with PIN and confirmed on the lock",
                        {"user_id": user_id, "credential_slot": user_id, "method": service},
                    )
                    await self.store.async_save(self.data)
                return user_id
            errors.append(f"{service}: write accepted but the lock did not report user {user_id}")

        async with self._lock:
            self._add_audit(
                "combined_user_code_failed",
                "Lock did not confirm the user/PIN write",
                {"user_id": user_id, "attempts": errors},
            )
            await self.store.async_save(self.data)
        raise HomeAssistantError(
            f"The lock did not confirm user {user_id}. On Kwikset locks this usually means the "
            "PIN duplicates an existing code or is outside 4-8 digits. Try a different PIN."
        )

    async def _verify_user_present(self, user_id: int) -> bool:
        """Force a live read of a User Code slot and confirm Z-Wave JS reports the user."""

        return await self._verify_slot(user_id, expect_present=True)

    async def _verify_slot(self, user_id: int, expect_present: bool) -> bool:
        for attempt in range(VERIFY_ATTEMPTS):
            try:
                # Refreshes the Z-Wave JS value cache from the lock (no response data).
                await self._call_zwave(
                    ZWAVE_INVOKE_CC_API,
                    {
                        "command_class": ZWAVE_USER_CODE_COMMAND_CLASS,
                        "method_name": "get",
                        "parameters": [user_id],
                    },
                )
            except HomeAssistantError as err:
                _LOGGER.debug("User Code get for slot %s failed: %s", user_id, err)
            try:
                response = await self._call_zwave(ZWAVE_GET_USERS, return_response=True)
            except HomeAssistantError as err:
                _LOGGER.debug("get_users during verification failed: %s", err)
                response = None
            users = normalize_users_response(response, self.lock_entity_id).get("users", [])
            present = any(int(user.get("user_id") or 0) == user_id for user in users)
            if present == expect_present:
                return True
            if attempt < VERIFY_ATTEMPTS - 1:
                await asyncio.sleep(VERIFY_DELAY_SECONDS)
        return False

    async def _clear_user_code(self, slot: int) -> None:
        """Remove a PIN (and therefore the user) from a combined-storage lock, verified."""

        try:
            await self._call_zwave(ZWAVE_CLEAR_LOCK_USERCODE, {"code_slot": slot})
        except HomeAssistantError:
            await self._call_zwave(ZWAVE_DELETE_USER, {"user_id": slot})
        if not await self._verify_slot(slot, expect_present=False):
            raise HomeAssistantError(f"The lock still reports a code in slot {slot} after clearing it")

    async def _check_duplicate_pin(self, pin: str, exclude_slot: int | None = None) -> None:
        """Refuse a PIN that matches another slot. Compared in memory only, never stored."""

        try:
            response = await self._call_zwave(ZWAVE_GET_LOCK_USERCODE, return_response=True)
        except HomeAssistantError:
            return  # Lock without User Code CC values; the lock itself will reject duplicates.
        payload = response.get(self.lock_entity_id, response) if isinstance(response, dict) else {}
        if not isinstance(payload, dict):
            return
        for slot, entry in payload.items():
            try:
                slot_number = int(slot)
            except (TypeError, ValueError):
                continue
            if exclude_slot is not None and slot_number == int(exclude_slot):
                continue
            if isinstance(entry, dict) and entry.get("in_use") and str(entry.get("usercode") or "") == pin:
                raise LockManagerValidationError(
                    f"That PIN is already used by slot {slot_number}. Kwikset locks reject duplicate codes."
                )

    def _requires_combined_user_code(self, err: Exception) -> bool:
        """Return True when a lock rejected split user and credential writes."""

        detail = str(err).lower()
        return (
            "zw0322" in detail
            or "z-wave error 322" in detail
            or "users and codes must be stored together" in detail
            or "adduser" in detail
        )

    def _set_user_variants(
        self,
        service_data: dict[str, Any],
        allow_omit_active: bool,
    ) -> list[dict[str, Any]]:
        """Return ordered set_user payload variants."""

        variants: list[dict[str, Any]] = []

        def add_variant(payload: dict[str, Any]) -> None:
            clean = {key: value for key, value in payload.items() if value is not None}
            if clean not in variants:
                variants.append(clean)

        add_variant(service_data)
        if "credential_rule" in service_data:
            add_variant({key: value for key, value in service_data.items() if key != "credential_rule"})
        if allow_omit_active and "active" in service_data:
            add_variant({key: value for key, value in service_data.items() if key != "active"})
            add_variant(
                {
                    key: value
                    for key, value in service_data.items()
                    if key not in {"credential_rule", "active"}
                }
            )
        if allow_omit_active and service_data.get("user_type") == USER_TYPE_GENERAL:
            minimal: dict[str, Any] = {"user_id": service_data["user_id"]}
            if "user_name" in service_data:
                minimal["user_name"] = service_data["user_name"]
            add_variant(minimal)
        return variants

    def _safe_error_detail(
        self, service: str, err: Exception, service_data: dict[str, Any] | None = None
    ) -> str:
        """Return a user-facing error detail without exposing credentials."""

        carries_secret = bool(service_data) and any(key in service_data for key in _SECRET_SERVICE_KEYS)
        detail = str(err).strip()
        if service == ZWAVE_SET_CREDENTIAL or carries_secret:
            # Keep the Z-Wave error code (safe and actionable), drop everything else.
            code = next((part for part in detail.replace("(", " ").replace(")", " ").split() if part.startswith("ZW")), None)
            suffix = f" ({code})" if code else ""
            return f"{suffix}. Check Home Assistant logs for the detailed credential error"
        if not detail:
            return ""
        return f": {detail}"

    def _looks_like_response_unsupported(self, err: Exception) -> bool:
        """Return True when a HA action failed only because response data was requested."""

        detail = str(err).lower()
        return "response" in detail and ("not support" in detail or "does not support" in detail)

    async def _notify(self, title: str, message: str, critical: bool = False) -> None:
        """Send a notification.

        Critical events (failed revocation, jam, duplicate PIN, unknown or
        emergency user) always raise a persistent notification, whatever the
        notifications setting says.
        """

        if critical:
            try:
                await self.hass.services.async_call(
                    "persistent_notification",
                    "create",
                    {
                        "title": f"Kwikset Lock Manager: {title}",
                        "message": message,
                        "notification_id": f"{DOMAIN}_{self.entry.entry_id}_{title.lower().replace(' ', '_')}",
                    },
                    blocking=False,
                )
            except Exception as err:  # noqa: BLE001
                _LOGGER.warning("Could not create persistent notification: %s", err)
        if not self.settings.get("notifications_enabled") or not self.notify_service:
            return
        if "." not in self.notify_service:
            return
        domain, service = self.notify_service.split(".", 1)
        await self.hass.services.async_call(
            domain,
            service,
            {"title": title, "message": message},
            blocking=False,
        )

    def _capabilities(self) -> dict[str, Any]:
        """Return current capabilities with a Kwikset 918 fallback."""

        return normalize_capabilities(self.data.get("capabilities") or DEFAULT_KWIKSET_918_CAPABILITIES)

    def _max_pin_slots(self, capabilities: dict[str, Any]) -> int:
        """Return supported PIN slot count."""

        return int(
            capabilities.get("supported_credential_types", {})
            .get(CREDENTIAL_TYPE_PIN_CODE, {})
            .get("num_slots", capabilities.get("max_users", 250))
        )

    def _assign_user_id(self, payload: dict[str, Any]) -> int:
        """Assign the first available user ID in the preferred range."""

        users = self.data.get("users", {})
        occupied = {int(key) for key in users}
        lock_users = self.data.get("last_users", {}).get("users", [])
        occupied.update(int(user.get("user_id")) for user in lock_users if user.get("user_id"))
        category = payload.get(ATTR_CATEGORY)
        if category in (CATEGORY_TEMPORARY_GUEST, "Contractor", "Cleaner", "House sitter"):
            ranges = [self.settings["temporary_user_range"], self.settings["advanced_user_range"]]
        elif category == CATEGORY_EMERGENCY:
            ranges = [self.settings["emergency_user_range"], self.settings["advanced_user_range"]]
        else:
            ranges = [self.settings["permanent_user_range"], self.settings["advanced_user_range"]]
        for start, end in ranges:
            for candidate in range(int(start), int(end) + 1):
                if candidate not in occupied:
                    return candidate
        max_users = int(self._capabilities().get("max_users", 250))
        for candidate in range(1, max_users + 1):
            if candidate not in occupied:
                return candidate
        raise LockManagerValidationError("No available lock user slots")

    def _coerce_range(self, value: Any, default: list[int]) -> list[int]:
        """Validate a user ID range."""

        if isinstance(value, str):
            parts = value.replace("-", ",").split(",")
        else:
            parts = list(value or default)
        if len(parts) != 2:
            raise LockManagerValidationError("Ranges must have a start and end")
        start = validate_user_id(parts[0], 250)
        end = validate_user_id(parts[1], 250)
        if start > end:
            raise LockManagerValidationError("Range start must be before range end")
        return [start, end]

    def _response_field(self, response: dict[str, Any] | None, field: str, default: Any = None) -> Any:
        """Pull a field from a service response keyed by entity."""

        if not isinstance(response, dict):
            return default
        payload = response.get(self.lock_entity_id)
        if isinstance(payload, dict) and payload.get(field) is not None:
            return payload[field]
        if response.get(field) is not None:
            return response[field]
        if len(response) == 1:
            value = next(iter(response.values()))
            if isinstance(value, dict) and value.get(field) is not None:
                return value[field]
        return default

    def _add_audit(self, action: str, message: str, details: dict[str, Any]) -> None:
        """Append a sanitized audit entry."""

        if not self.settings.get("audit_log_enabled", True):
            return
        log = self.data.setdefault("audit_log", [])
        clean_details = sanitize_for_storage(details)
        last = log[-1] if log else None
        if (
            last
            and last.get("action") == action
            and last.get("message") == message
            and (last.get("details") or {}).get("user_id") == clean_details.get("user_id")
        ):
            # Collapse repeats so one failing user can't flush the history.
            last["count"] = int(last.get("count") or 1) + 1
            last["last_timestamp"] = now_iso()
            return
        entry = {
            "timestamp": now_iso(),
            "action": action,
            "message": message,
            "details": clean_details,
        }
        log.append(entry)
        self.data["audit_log"] = self.data["audit_log"][-MAX_AUDIT_EVENTS:]

    async def _mark_needs_attention(self, user_id: int | None, message: str, exhaust: bool = False) -> None:
        """Record a failed scheduled action; stop retrying after MAX_SCHEDULE_FAILURES."""

        if user_id is None:
            return
        timestamp = now_iso()
        async with self._lock:
            user = self.data.setdefault("users", {}).setdefault(str(user_id), default_user_metadata(user_id, timestamp))
            failures = int(user.get("schedule_failures") or 0) + 1
            user["schedule_failures"] = MAX_SCHEDULE_FAILURES if exhaust else failures
            user["needs_attention"] = True
            user["schedule_status"] = "needs_attention"
            user["last_schedule_error"] = message
            user["updated_at"] = timestamp
            self._add_audit("schedule_failed", message, {"user_id": user_id})
            await self.store.async_save(self.data)

    def _require_destructive_enabled(self) -> None:
        """Require the destructive actions setting before deleting lock data."""

        if not self.settings.get("destructive_actions_enabled"):
            raise HomeAssistantError("Destructive actions are disabled in Kwikset Lock Manager settings")

    def _stats(self, users: list[dict[str, Any]]) -> dict[str, int]:
        """Calculate frontend counters."""

        return {
            "configured_users": len(users),
            "active_users": sum(1 for user in users if user.get("active")),
            "temporary_users": sum(
                1 for user in users if user.get("schedule_type") in (SCHEDULE_TEMPORARY, SCHEDULE_ONE_TIME)
            ),
            "expired_users": sum(1 for user in users if user.get("schedule_status") == "expired"),
            "needs_attention": sum(
                1
                for user in users
                if user.get("needs_attention") or user.get("pin_status") == PIN_STATUS_NEEDS_SYNC
            ),
        }


def pin_length_hint(capabilities: dict[str, Any]) -> str:
    """Return a human-friendly PIN length range."""

    minimum, maximum = pin_limits(capabilities)
    return f"{minimum}-{maximum} digits"
