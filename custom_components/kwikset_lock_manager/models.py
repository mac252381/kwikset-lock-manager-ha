"""Pure data helpers for Kwikset Lock Manager.

This module intentionally avoids Home Assistant imports so validation and
metadata safety can be tested without a running Home Assistant instance.
"""

from __future__ import annotations

from copy import deepcopy
from datetime import datetime, time, timezone, tzinfo
from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from .const import (
    CATEGORY_OTHER,
    CREDENTIAL_RULE_SINGLE,
    CREDENTIAL_TYPE_PIN_CODE,
    DEFAULT_KWIKSET_918_CAPABILITIES,
    EXPIRATION_DEACTIVATE,
    MAX_SCHEDULE_FAILURES,
    PIN_STATUS_NEEDS_SYNC,
    PIN_STATUS_NOT_SET,
    PIN_STATUS_SET,
    PIN_STATUS_UNKNOWN,
    SCHEDULE_CONTRACTOR,
    SCHEDULE_DISABLED,
    SCHEDULE_ONE_TIME,
    SCHEDULE_PERMANENT,
    SCHEDULE_STATUS_ACTIVE_TEMPORARY,
    SCHEDULE_STATUS_DISABLED,
    SCHEDULE_STATUS_EXPIRED,
    SCHEDULE_STATUS_NEEDS_ATTENTION,
    SCHEDULE_STATUS_OUTSIDE_WINDOW,
    SCHEDULE_STATUS_PENDING,
    SCHEDULE_STATUS_PERMANENT,
    SCHEDULE_TEMPORARY,
    USER_TYPE_GENERAL,
)

SECRET_KEYS = {
    "pin",
    "pins",
    "code",
    "codes",
    "password",
    "passwords",
    "credential_data",
    "credentialData",
    "data",
}

USER_ID_KEYS = {
    "user_id",
    "userid",
    "userId",
    "user",
    "user code",
    "usercode",
    "userCode",
    "user code slot",
    "userCodeSlot",
    "code_slot",
    "codeSlot",
    "slot",
}


class LockManagerValidationError(ValueError):
    """Raised when user input would create an unsafe or invalid lock action."""


# Local timezone used for contractor day/time windows. Datetimes are stored in
# UTC, but "Mon 08:00-17:00" is a wall-clock rule in the home's timezone. The
# coordinator sets this from hass.config.time_zone at startup.
_LOCAL_TZ: tzinfo | None = None


def set_local_timezone(tz_name: str | None) -> None:
    """Set the timezone used to evaluate day/time windows."""

    global _LOCAL_TZ  # noqa: PLW0603 - module-level config for pure helpers
    if not tz_name:
        _LOCAL_TZ = None
        return
    try:
        _LOCAL_TZ = ZoneInfo(tz_name)
    except ZoneInfoNotFoundError:
        _LOCAL_TZ = None


def local_timezone() -> tzinfo:
    """Return the configured local timezone, or the host timezone."""

    return _LOCAL_TZ or datetime.now().astimezone().tzinfo or timezone.utc


def now_iso() -> str:
    """Return an ISO timestamp in UTC."""

    return datetime.now(timezone.utc).isoformat()


def parse_datetime(value: Any) -> datetime | None:
    """Parse an ISO datetime and normalize it to UTC when possible."""

    if value in (None, ""):
        return None
    if isinstance(value, datetime):
        parsed = value
    elif isinstance(value, str):
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    else:
        raise LockManagerValidationError("datetime values must be ISO strings")

    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def parse_time(value: Any) -> time | None:
    """Parse an HH:MM or HH:MM:SS value."""

    if value in (None, ""):
        return None
    if isinstance(value, time):
        return value
    if isinstance(value, str):
        return time.fromisoformat(value)
    raise LockManagerValidationError("time values must be strings")


def unwrap_entity_response(response: dict[str, Any], entity_id: str | None = None) -> dict[str, Any]:
    """Return the payload keyed by entity_id, or the only payload in a response."""

    if not isinstance(response, dict):
        return {}
    if entity_id and isinstance(response.get(entity_id), dict):
        return response[entity_id]
    if len(response) == 1:
        first = next(iter(response.values()))
        return first if isinstance(first, dict) else {}
    return response


def normalize_capabilities(
    response: dict[str, Any] | None, entity_id: str | None = None
) -> dict[str, Any]:
    """Normalize a Z-Wave JS credential capabilities response."""

    payload = unwrap_entity_response(response or {}, entity_id)
    merged = deepcopy(DEFAULT_KWIKSET_918_CAPABILITIES)
    merged.update({key: value for key, value in payload.items() if key != "supported_credential_types"})
    merged["supported_user_types"] = list(payload.get("supported_user_types") or merged["supported_user_types"])
    merged["supported_credential_rules"] = list(
        payload.get("supported_credential_rules") or merged["supported_credential_rules"]
    )
    merged["supported_credential_types"] = deepcopy(
        payload.get("supported_credential_types") or merged["supported_credential_types"]
    )
    merged["source"] = "live" if payload else merged.get("source", "kwikset_918_default")
    return merged


def pin_limits(capabilities: dict[str, Any] | None) -> tuple[int, int]:
    """Return min/max PIN lengths from capabilities."""

    capabilities = normalize_capabilities(capabilities or {})
    pin_info = capabilities.get("supported_credential_types", {}).get(CREDENTIAL_TYPE_PIN_CODE, {})
    return int(pin_info.get("min_length", 4)), int(pin_info.get("max_length", 10))


def validate_pin(pin: Any, capabilities: dict[str, Any] | None = None) -> str:
    """Validate a PIN while preserving leading zeros."""

    if not isinstance(pin, str):
        raise LockManagerValidationError("PIN must be provided as a string")

    value = pin.strip()
    min_length, max_length = pin_limits(capabilities)
    if not value:
        raise LockManagerValidationError("PIN is required")
    if not value.isdigit():
        raise LockManagerValidationError("PIN must contain digits only")
    if len(value) < min_length:
        raise LockManagerValidationError(f"PIN must be at least {min_length} digits")
    if len(value) > max_length:
        raise LockManagerValidationError(f"PIN must be no more than {max_length} digits")
    return value


def validate_user_id(user_id: Any, max_users: int = 250) -> int:
    """Validate and coerce a Z-Wave lock user ID."""

    try:
        value = int(user_id)
    except (TypeError, ValueError) as err:
        raise LockManagerValidationError("User ID must be a number") from err
    if value < 1 or value > max_users:
        raise LockManagerValidationError(f"User ID must be between 1 and {max_users}")
    return value


def validate_credential_slot(slot: Any, max_slots: int = 250) -> int:
    """Validate and coerce a credential slot."""

    try:
        value = int(slot)
    except (TypeError, ValueError) as err:
        raise LockManagerValidationError("Credential slot must be a number") from err
    if value < 1 or value > max_slots:
        raise LockManagerValidationError(f"Credential slot must be between 1 and {max_slots}")
    return value


def sanitize_for_storage(value: Any) -> Any:
    """Recursively remove possible credential material from persisted data."""

    if isinstance(value, dict):
        sanitized: dict[str, Any] = {}
        for key, child in value.items():
            if str(key) in SECRET_KEYS:
                continue
            sanitized[str(key)] = sanitize_for_storage(child)
        return sanitized
    if isinstance(value, list):
        return [sanitize_for_storage(child) for child in value]
    return value


def contains_plaintext_secret(value: Any) -> bool:
    """Return True if a structure still contains a secret-bearing key."""

    if isinstance(value, dict):
        for key, child in value.items():
            if str(key) in SECRET_KEYS and child not in (None, "", []):
                return True
            if contains_plaintext_secret(child):
                return True
    if isinstance(value, list):
        return any(contains_plaintext_secret(child) for child in value)
    return False


def sanitize_credentials(credentials: list[dict[str, Any]] | None) -> list[dict[str, Any]]:
    """Remove credential data while retaining type/slot references."""

    sanitized: list[dict[str, Any]] = []
    for credential in credentials or []:
        clean = sanitize_for_storage(credential)
        clean["has_data"] = any(key in credential for key in SECRET_KEYS)
        sanitized.append(clean)
    return sanitized


def normalize_users_response(
    response: dict[str, Any] | None, entity_id: str | None = None
) -> dict[str, Any]:
    """Normalize and sanitize a Z-Wave JS get_users response."""

    payload = unwrap_entity_response(response or {}, entity_id)
    users: list[dict[str, Any]] = []
    for user in payload.get("users") or []:
        if not isinstance(user, dict):
            continue
        clean = sanitize_for_storage(user)
        credentials = sanitize_credentials(user.get("credentials"))
        clean["credentials"] = credentials
        pin_slots = [
            credential.get("slot")
            for credential in credentials
            if credential.get("type") == CREDENTIAL_TYPE_PIN_CODE and credential.get("slot") is not None
        ]
        clean["credential_slot"] = int(pin_slots[0]) if pin_slots else None
        clean["pin_status"] = PIN_STATUS_SET if pin_slots else PIN_STATUS_NOT_SET
        users.append(clean)
    return {
        "max_users": int(payload.get("max_users") or DEFAULT_KWIKSET_918_CAPABILITIES["max_users"]),
        "users": users,
    }


def default_user_metadata(user_id: int, timestamp: str | None = None) -> dict[str, Any]:
    """Create local-only metadata for a lock user."""

    stamp = timestamp or now_iso()
    return {
        "user_id": user_id,
        "credential_slot": None,
        "display_name": f"User {user_id}",
        "category": CATEGORY_OTHER,
        "user_type": USER_TYPE_GENERAL,
        "credential_rule": CREDENTIAL_RULE_SINGLE,
        "active": False,
        "lock_user_present": False,
        "pin_status": PIN_STATUS_UNKNOWN,
        "schedule_type": SCHEDULE_PERMANENT,
        "schedule_status": SCHEDULE_STATUS_PERMANENT,
        "start_datetime": None,
        "end_datetime": None,
        "allowed_days": [],
        "allowed_start_time": None,
        "allowed_end_time": None,
        "expiration_behavior": EXPIRATION_DEACTIVATE,
        "notes": "",
        "created_at": stamp,
        "updated_at": stamp,
        "last_sync_at": None,
        "last_lock_event": None,
        "last_used_at": None,
        "needs_attention": False,
    }


def schedule_retries_exhausted(user: dict[str, Any]) -> bool:
    """Return True once scheduled actions for a user have failed too often."""

    try:
        failures = int(user.get("schedule_failures") or 0)
    except (TypeError, ValueError):
        failures = 0
    return failures >= MAX_SCHEDULE_FAILURES


def reconcile_metadata_with_lock_users(
    metadata_users: dict[str, Any], users_response: dict[str, Any], timestamp: str | None = None
) -> dict[str, Any]:
    """Merge lock users into local metadata without deleting local labels/notes."""

    stamp = timestamp or now_iso()
    output: dict[str, Any] = {}
    seen: set[str] = set()
    for lock_user in users_response.get("users") or []:
        user_id = validate_user_id(lock_user.get("user_id"), users_response.get("max_users", 250))
        key = str(user_id)
        seen.add(key)
        existing = default_user_metadata(user_id, stamp)
        existing.update(sanitize_for_storage(metadata_users.get(key, {})))
        display_name = existing.get("display_name") or lock_user.get("user_name") or f"User {user_id}"
        existing.update(
            {
                "user_id": user_id,
                "display_name": display_name,
                "user_type": lock_user.get("user_type") or existing.get("user_type"),
                "credential_rule": lock_user.get("credential_rule") or existing.get("credential_rule"),
                "active": bool(lock_user.get("active", False)),
                "credential_slot": lock_user.get("credential_slot") or existing.get("credential_slot"),
                "pin_status": lock_user.get("pin_status") or existing.get("pin_status"),
                "lock_user_present": True,
                "last_sync_at": stamp,
                "updated_at": stamp,
                "needs_attention": schedule_retries_exhausted(existing),
            }
        )
        existing["schedule_status"] = schedule_status(existing)
        output[key] = existing

    for key, user in (metadata_users or {}).items():
        if key in seen:
            continue
        clean = sanitize_for_storage(user)
        user_id = validate_user_id(clean.get("user_id", key), users_response.get("max_users", 250))
        existing = default_user_metadata(user_id, stamp)
        existing.update(clean)
        existing["lock_user_present"] = False
        existing["active"] = False
        existing["last_sync_at"] = stamp
        # A user we believe holds a PIN but the lock does not report is a sync
        # problem. Keep flagging it on every refresh (not just the first), so the
        # scheduler does not alternate between "needs attention" and retrying.
        expected_pin = existing.get("pin_status") in (PIN_STATUS_SET, PIN_STATUS_NEEDS_SYNC)
        existing["needs_attention"] = expected_pin or schedule_retries_exhausted(existing)
        if existing.get("pin_status") == PIN_STATUS_SET:
            existing["pin_status"] = PIN_STATUS_NEEDS_SYNC
        existing["schedule_status"] = SCHEDULE_STATUS_NEEDS_ATTENTION if existing["needs_attention"] else schedule_status(existing)
        output[str(user_id)] = existing

    return output


def schedule_status(user: dict[str, Any], now: datetime | None = None) -> str:
    """Return a display status for a user's schedule."""

    current = now or datetime.now(timezone.utc)
    schedule_type = user.get("schedule_type") or SCHEDULE_PERMANENT
    if user.get("needs_attention"):
        return SCHEDULE_STATUS_NEEDS_ATTENTION
    if schedule_type == SCHEDULE_DISABLED:
        return SCHEDULE_STATUS_DISABLED
    if schedule_type == SCHEDULE_PERMANENT:
        return SCHEDULE_STATUS_PERMANENT if user.get("active") else SCHEDULE_STATUS_DISABLED

    start = parse_datetime(user.get("start_datetime"))
    end = parse_datetime(user.get("end_datetime"))
    if start and current < start:
        return SCHEDULE_STATUS_PENDING
    if end and current >= end:
        return SCHEDULE_STATUS_EXPIRED

    if schedule_type == SCHEDULE_CONTRACTOR and not within_allowed_window(user, current):
        return SCHEDULE_STATUS_OUTSIDE_WINDOW

    if schedule_type in (SCHEDULE_TEMPORARY, SCHEDULE_ONE_TIME, SCHEDULE_CONTRACTOR):
        return SCHEDULE_STATUS_ACTIVE_TEMPORARY if user.get("active") else SCHEDULE_STATUS_PENDING
    return SCHEDULE_STATUS_NEEDS_ATTENTION


def within_allowed_window(user: dict[str, Any], now: datetime | None = None) -> bool:
    """Return whether a contractor schedule is inside its allowed day/time window."""

    current = (now or datetime.now(timezone.utc))
    if current.tzinfo is None:
        current = current.replace(tzinfo=timezone.utc)
    current = current.astimezone(local_timezone())
    days = user.get("allowed_days") or []
    if days:
        current_day = current.strftime("%a").lower()[:3]
        normalized = {str(day).lower()[:3] for day in days}
        if current_day not in normalized:
            return False

    start_time = parse_time(user.get("allowed_start_time"))
    end_time = parse_time(user.get("allowed_end_time"))
    if start_time and current.timetz().replace(tzinfo=None) < start_time:
        return False
    if end_time and current.timetz().replace(tzinfo=None) >= end_time:
        return False
    return True


def scheduled_action(user: dict[str, Any], now: datetime | None = None) -> str:
    """Return the scheduler action needed for a user."""

    current = now or datetime.now(timezone.utc)
    schedule_type = user.get("schedule_type") or SCHEDULE_PERMANENT
    active = bool(user.get("active"))
    if user.get("needs_attention") or schedule_type == SCHEDULE_PERMANENT:
        return "none"
    if schedule_type == SCHEDULE_DISABLED:
        return "deactivate" if active else "none"
    if schedule_type == SCHEDULE_ONE_TIME and user.get("one_time_used"):
        return "expire"

    start = parse_datetime(user.get("start_datetime"))
    end = parse_datetime(user.get("end_datetime"))
    if start and current < start:
        return "deactivate" if active else "none"
    if end and current >= end:
        # Expire once. Re-running it every cycle would hit the lock for nothing.
        still_has_access = active or (
            user.get("lock_user_present")
            and user.get("pin_status") == PIN_STATUS_SET
            and user.get("schedule_status") != SCHEDULE_STATUS_EXPIRED
        )
        return "expire" if still_has_access else "none"
    if schedule_type == SCHEDULE_CONTRACTOR and not within_allowed_window(user, current):
        return "deactivate" if active else "none"
    if schedule_type in (SCHEDULE_TEMPORARY, SCHEDULE_ONE_TIME, SCHEDULE_CONTRACTOR):
        return "none" if active else "activate"
    return "none"


def extract_user_id_from_event(event_data: dict[str, Any]) -> int | None:
    """Best-effort extraction of a Z-Wave user ID from event data."""

    def walk(value: Any) -> int | None:
        if isinstance(value, dict):
            for key, child in value.items():
                normalized = str(key).replace("_", "").replace(" ", "").lower()
                if normalized in {item.replace("_", "").replace(" ", "").lower() for item in USER_ID_KEYS}:
                    try:
                        return int(child)
                    except (TypeError, ValueError):
                        pass
                found = walk(child)
                if found is not None:
                    return found
        if isinstance(value, list):
            for child in value:
                found = walk(child)
                if found is not None:
                    return found
        return None

    user_id = walk(event_data)
    return user_id if user_id and user_id > 0 else None


def event_label(event_data: dict[str, Any]) -> str:
    """Return a human-readable event label."""

    parts = [
        event_data.get("event_label"),
        event_data.get("label"),
        event_data.get("property_name"),
        event_data.get("value"),
        event_data.get("notification_type"),
    ]
    return " / ".join(str(part) for part in parts if part not in (None, ""))


def is_keypad_unlock_event(event_data: dict[str, Any]) -> bool:
    """Return True for keypad unlock operation events."""

    label = event_label(event_data).lower()
    return "keypad" in label and "unlock" in label


def is_jammed_event(event_data: dict[str, Any]) -> bool:
    """Return True for likely lock-jammed events."""

    return "jam" in event_label(event_data).lower()


def is_duplicate_code_event(event_data: dict[str, Any]) -> bool:
    """Return True when the lock rejected a new code as a duplicate.

    Z-Wave Access Control notification (type 6) event 15: "New user code not
    added due to duplicate code".
    """

    if event_data.get("type") == 6 and event_data.get("event") == 15:
        return True
    return "duplicate" in event_label(event_data).lower()
