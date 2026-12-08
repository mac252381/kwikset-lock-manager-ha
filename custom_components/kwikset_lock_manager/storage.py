"""Storage helper for Kwikset Lock Manager."""

from __future__ import annotations

from copy import deepcopy
from typing import Any

from homeassistant.core import HomeAssistant
from homeassistant.helpers.storage import Store

from .const import DEFAULT_KWIKSET_918_CAPABILITIES, DEFAULT_SETTINGS, STORAGE_KEY, STORAGE_VERSION, VERSION
from .models import contains_plaintext_secret, sanitize_for_storage


class KwiksetLockManagerStore:
    """Persist metadata without storing PINs or credential data."""

    def __init__(self, hass: HomeAssistant, entry_id: str) -> None:
        """Initialize the store."""

        self._store: Store[dict[str, Any]] = Store(
            hass,
            STORAGE_VERSION,
            f"{STORAGE_KEY}.{entry_id}",
        )

    async def async_load(self) -> dict[str, Any]:
        """Load metadata, creating a safe default shape when empty."""

        data = await self._store.async_load()
        if not isinstance(data, dict):
            data = {}
        data = sanitize_for_storage(data)
        data.setdefault("settings", {})
        settings = deepcopy(DEFAULT_SETTINGS)
        settings.update(data["settings"])
        data["settings"] = settings
        data.setdefault("capabilities", deepcopy(DEFAULT_KWIKSET_918_CAPABILITIES))
        data.setdefault("users", {})
        data.setdefault("last_users", {"max_users": DEFAULT_KWIKSET_918_CAPABILITIES["max_users"], "users": []})
        data.setdefault("audit_log", [])
        data.setdefault("last_capability_refresh_at", None)
        data.setdefault("last_user_refresh_at", None)
        data.setdefault("last_schedule_reconcile_at", None)
        data.setdefault("last_keypad_event", None)
        return data

    async def async_save(self, data: dict[str, Any]) -> None:
        """Save sanitized metadata."""

        clean = sanitize_for_storage(data)
        if contains_plaintext_secret(clean):
            raise ValueError("Refusing to persist credential material")
        await self._store.async_save(clean)


def export_safe_metadata(data: dict[str, Any]) -> dict[str, Any]:
    """Return a safe export payload."""

    clean = sanitize_for_storage(data)
    if contains_plaintext_secret(clean):
        raise ValueError("Refusing to export credential material")
    return {
        "format": "kwikset_lock_manager_metadata",
        "version": STORAGE_VERSION,
        "integration_version": VERSION,
        "data": clean,
    }
