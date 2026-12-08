"""Coordinator tests against a simulated Kwikset 918 (combined user/PIN storage).

Home Assistant is stubbed so these run with plain unittest:
    python3 -m unittest discover -s tests
"""

from __future__ import annotations

import asyncio
import importlib.util
import sys
import types
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PACKAGE_DIR = ROOT / "custom_components" / "kwikset_lock_manager"
LOCK = "lock.living_room_front_door_lock"


# ---------------------------------------------------------------- HA stubs
class HomeAssistantError(Exception):
    pass


def _install_stubs() -> None:
    def mod(name: str, **attrs):
        module = sys.modules.get(name) or types.ModuleType(name)
        for key, value in attrs.items():
            setattr(module, key, value)
        sys.modules[name] = module
        return module

    mod("homeassistant")
    mod("homeassistant.config_entries", ConfigEntry=object)
    mod("homeassistant.const", ATTR_ENTITY_ID="entity_id")
    mod("homeassistant.core", Event=object, HomeAssistant=object, callback=lambda func: func)
    mod("homeassistant.exceptions", HomeAssistantError=HomeAssistantError)
    mod("homeassistant.helpers")
    mod("homeassistant.helpers.entity_registry", async_get=lambda hass: types.SimpleNamespace(async_get=lambda _e: None))
    mod("homeassistant.helpers.event", async_track_time_interval=lambda *a, **k: (lambda: None))
    mod("homeassistant.helpers.storage", Store=object)


def _load(name: str):
    package_name = "custom_components.kwikset_lock_manager"
    custom_components = sys.modules.setdefault("custom_components", types.ModuleType("custom_components"))
    custom_components.__path__ = [str(ROOT / "custom_components")]
    package = sys.modules.setdefault(package_name, types.ModuleType(package_name))
    package.__path__ = [str(PACKAGE_DIR)]
    full = f"{package_name}.{name}"
    if full in sys.modules and getattr(sys.modules[full], "__file__", None):
        return sys.modules[full]
    spec = importlib.util.spec_from_file_location(full, PACKAGE_DIR / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    sys.modules[full] = module
    spec.loader.exec_module(module)
    return module


_install_stubs()
const = _load("const")
models = _load("models")
_load("scheduler")
_load("storage")
coordinator = _load("coordinator")
coordinator.VERIFY_DELAY_SECONDS = 0


# ---------------------------------------------------------------- fakes
class FakeKwikset918:
    """Z-Wave JS behaviour of a User Code CC lock, as observed on node 7."""

    def __init__(self, codes: dict[int, str] | None = None, drop_writes: bool = False):
        self.codes: dict[int, str] = dict(codes or {})
        self.drop_writes = drop_writes
        self.calls: list[tuple[str, str, dict]] = []
        self.notifications: list[dict] = []

    def _zw0322(self):
        raise HomeAssistantError(
            "Failed to set user: zwave_error: Z-Wave error 322 - On this device, users and codes "
            "must be stored together. To add a new user, use the addUser() method and provide a "
            "credential. (ZW0322)"
        )

    def _store(self, slot: int, pin: str):
        if self.drop_writes or pin in self.codes.values():
            return  # Kwikset silently refuses duplicates
        self.codes[slot] = pin

    async def async_call(self, domain, service, data, target=None, blocking=True, return_response=False):
        self.calls.append((domain, service, dict(data or {})))
        if domain == "persistent_notification":
            self.notifications.append(dict(data))
            return None
        assert domain == "zwave_js", (domain, service)
        if service == "set_user":
            if "credential_data" not in data:
                self._zw0322()
            self._store(int(data["user_id"]), data["credential_data"])
            return {LOCK: {"user_id": int(data["user_id"]), "credential_slot": int(data["user_id"])}}
        if service == "set_credential":
            self._zw0322()
        if service == "set_lock_usercode":
            self._store(int(data["code_slot"]), data["usercode"])
            return None
        if service in ("clear_lock_usercode",):
            self.codes.pop(int(data["code_slot"]), None)
            return None
        if service == "delete_user":
            self.codes.pop(int(data["user_id"]), None)
            return None
        if service == "invoke_cc_api":
            return None
        if service == "get_users":
            return {
                LOCK: {
                    "max_users": 250,
                    "users": [
                        {"user_id": slot, "active": True, "user_type": "general",
                         "credentials": [{"type": "pin_code", "slot": slot}]}
                        for slot in sorted(self.codes)
                    ],
                }
            }
        if service == "get_lock_usercode":
            return {LOCK: {str(slot): {"usercode": pin, "in_use": True} for slot, pin in self.codes.items()}}
        if service == "get_credential_capabilities":
            return {LOCK: dict(const.DEFAULT_KWIKSET_918_CAPABILITIES)}
        raise AssertionError(f"unexpected service {service}")


class FakeStore:
    def __init__(self, data=None):
        self.data = data or {}

    async def async_load(self):
        base = {
            "settings": dict(const.DEFAULT_SETTINGS),
            "capabilities": dict(const.DEFAULT_KWIKSET_918_CAPABILITIES),
            "users": {},
            "last_users": {"max_users": 250, "users": []},
            "audit_log": [],
        }
        base.update(self.data)
        return base

    async def async_save(self, data):
        assert not models.contains_plaintext_secret(models.sanitize_for_storage(data))
        self.data = data


def make_manager(lock: FakeKwikset918, stored=None):
    hass = types.SimpleNamespace(
        services=lock,
        config=types.SimpleNamespace(time_zone="America/Los_Angeles"),
        async_create_task=lambda coro: coro.close(),
        bus=types.SimpleNamespace(async_listen=lambda *a: (lambda: None)),
    )
    entry = types.SimpleNamespace(entry_id="entry1", options={}, data={const.CONF_LOCK_ENTITY_ID: LOCK})
    manager = coordinator.KwiksetLockManager(hass, entry, FakeStore(stored))
    return manager


def run(coro):
    return asyncio.run(coro)


async def _init(manager):
    manager.data = await manager.store.async_load()
    models.set_local_timezone(manager.hass.config.time_zone)
    manager._migrate_storage_mode()
    await manager.async_refresh_users(silent=True)


# ---------------------------------------------------------------- tests
class CombinedLockTests(unittest.TestCase):
    def test_zw0322_add_writes_user_and_pin_together_and_verifies(self):
        lock = FakeKwikset918({1: "1111", 2: "2222"})
        manager = make_manager(lock)

        async def go():
            await _init(manager)
            result = await manager.async_create_or_update_user(
                {"user_id": 6, "display_name": "Guest A", "pin": "135790", "confirm_pin": "135790"}
            )
            return result

        result = run(go())
        self.assertEqual(result["user_id"], 6)
        self.assertEqual(lock.codes[6], "135790")
        self.assertEqual(manager.storage_mode, const.STORAGE_MODE_COMBINED)
        user = manager.data["users"]["6"]
        self.assertTrue(user["lock_user_present"])
        self.assertEqual(user["pin_status"], const.PIN_STATUS_SET)
        self.assertFalse(models.contains_plaintext_secret(manager.data))

    def test_duplicate_pin_rejected_before_any_write(self):
        lock = FakeKwikset918({1: "1111"})
        manager = make_manager(lock)

        async def go():
            await _init(manager)
            await manager.async_create_or_update_user({"user_id": 6, "pin": "1111"})

        with self.assertRaises(models.LockManagerValidationError) as ctx:
            run(go())
        self.assertIn("slot 1", str(ctx.exception))
        self.assertNotIn("1111", str(ctx.exception))
        self.assertNotIn(6, lock.codes)

    def test_silently_dropped_write_is_reported_not_marked_present(self):
        lock = FakeKwikset918({1: "1111"}, drop_writes=True)
        manager = make_manager(lock)

        async def go():
            await _init(manager)
            await manager.async_create_or_update_user({"user_id": 7, "pin": "246810"})

        with self.assertRaises(HomeAssistantError) as ctx:
            run(go())
        self.assertIn("did not confirm", str(ctx.exception))
        self.assertNotIn("246810", str(ctx.exception))
        self.assertFalse(manager.data["users"].get("7", {}).get("lock_user_present", False))
        actions = [entry["action"] for entry in manager.data["audit_log"]]
        self.assertIn("combined_user_code_failed", actions)

    def test_future_start_rejected_on_combined_lock(self):
        lock = FakeKwikset918({1: "1111"})
        manager = make_manager(lock, {"storage_mode": "combined"})
        start = (datetime.now(timezone.utc) + timedelta(days=1)).isoformat()

        async def go():
            await _init(manager)
            await manager.async_create_or_update_user(
                {"user_id": 8, "pin": "975310", "schedule_type": "temporary_date_range", "start_datetime": start}
            )

        with self.assertRaises(models.LockManagerValidationError):
            run(go())
        self.assertNotIn(8, lock.codes)

    def test_deactivate_revokes_code_on_combined_lock(self):
        lock = FakeKwikset918({1: "1111", 6: "135790"})
        manager = make_manager(lock, {"storage_mode": "combined"})

        async def go():
            await _init(manager)
            await manager.async_deactivate_user(6)

        run(go())
        self.assertNotIn(6, lock.codes)
        user = manager.data["users"]["6"]
        self.assertFalse(user["lock_user_present"])
        self.assertEqual(user["pin_status"], const.PIN_STATUS_NOT_SET)

    def test_expiration_revokes_even_with_destructive_actions_disabled(self):
        lock = FakeKwikset918({1: "1111", 7: "246810"})
        past = (datetime.now(timezone.utc) - timedelta(minutes=5)).isoformat()
        stored = {
            "storage_mode": "combined",
            "users": {
                "7": {
                    "user_id": 7, "display_name": "Guest", "schedule_type": "temporary_date_range",
                    "start_datetime": "2026-01-01T00:00:00+00:00", "end_datetime": past,
                    "expiration_behavior": "deactivate_user", "pin_status": "set",
                    "lock_user_present": True, "active": True, "credential_slot": 7,
                }
            },
        }
        manager = make_manager(lock, stored)
        self.assertFalse(const.DEFAULT_SETTINGS["destructive_actions_enabled"])

        async def go():
            await _init(manager)
            await manager.async_reconcile_schedules()
            await manager.async_reconcile_schedules()  # second pass must be a no-op

        run(go())
        self.assertNotIn(7, lock.codes)
        self.assertEqual(manager.data["users"]["7"]["schedule_status"], const.SCHEDULE_STATUS_EXPIRED)
        clears = [c for c in lock.calls if c[1] == "clear_lock_usercode"]
        self.assertEqual(len(clears), 1)

    def test_storage_mode_migrated_from_v01_audit_log(self):
        stored = {
            "audit_log": [
                {"action": "set_user_failed", "message": "Z-Wave error 322 ... (ZW0322)", "details": {}},
            ]
        }
        manager = make_manager(FakeKwikset918(), stored)
        run(_init(manager))
        self.assertEqual(manager.storage_mode, const.STORAGE_MODE_COMBINED)

    def test_scheduler_stops_hitting_lock_for_missing_user(self):
        # v0.1.9 state for a temporary guest: metadata says PIN set, lock has nothing.
        lock = FakeKwikset918({1: "1111"})
        stored = {
            "storage_mode": "combined",
            "users": {
                "7": {
                    "user_id": 7, "schedule_type": "temporary_date_range",
                    "start_datetime": "2026-01-01T00:00:00+00:00",
                    "end_datetime": (datetime.now(timezone.utc) + timedelta(days=2)).isoformat(),
                    "pin_status": "set", "lock_user_present": True, "active": True,
                }
            },
        }
        manager = make_manager(lock, stored)

        async def go():
            await _init(manager)
            for _ in range(5):
                await manager.async_reconcile_schedules()

        run(go())
        writes = [c for c in lock.calls if c[1] in ("set_user", "set_lock_usercode", "set_credential")]
        self.assertEqual(writes, [])
        self.assertTrue(manager.data["users"]["7"]["needs_attention"])

    def test_error_detail_never_contains_pin(self):
        manager = make_manager(FakeKwikset918())
        err = HomeAssistantError("bad code 135790 rejected (ZW0322)")
        detail = manager._safe_error_detail("set_user", err, {"credential_data": "135790"})
        self.assertNotIn("135790", detail)
        self.assertIn("ZW0322", detail)

    def test_audit_log_collapses_repeats(self):
        manager = make_manager(FakeKwikset918())
        run(_init(manager))
        for _ in range(10):
            manager._add_audit("set_user_failed", "same", {"user_id": 6})
        repeats = [e for e in manager.data["audit_log"] if e["action"] == "set_user_failed"]
        self.assertEqual(len(repeats), 1)
        self.assertEqual(repeats[0]["count"], 10)


if __name__ == "__main__":
    unittest.main()
