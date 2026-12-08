from __future__ import annotations

import importlib.util
import sys
import types
import unittest
from datetime import datetime, timezone
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
PACKAGE_DIR = ROOT / "custom_components" / "kwikset_lock_manager"


def load_module(name: str):
    package_name = "custom_components.kwikset_lock_manager"
    custom_components = sys.modules.setdefault("custom_components", types.ModuleType("custom_components"))
    custom_components.__path__ = [str(ROOT / "custom_components")]
    package = sys.modules.setdefault(package_name, types.ModuleType(package_name))
    package.__path__ = [str(PACKAGE_DIR)]
    spec = importlib.util.spec_from_file_location(f"{package_name}.{name}", PACKAGE_DIR / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    sys.modules[f"{package_name}.{name}"] = module
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


const = load_module("const")
models = load_module("models")


class ModelTests(unittest.TestCase):
    def test_pin_validation_preserves_leading_zero(self):
        self.assertEqual(models.validate_pin("012345"), "012345")

    def test_pin_validation_rejects_bad_values(self):
        with self.assertRaises(models.LockManagerValidationError):
            models.validate_pin("123")
        with self.assertRaises(models.LockManagerValidationError):
            models.validate_pin("12345678901")
        with self.assertRaises(models.LockManagerValidationError):
            models.validate_pin("12A4")
        with self.assertRaises(models.LockManagerValidationError):
            models.validate_pin(1234)

    def test_capability_parsing_uses_kwikset_limits(self):
        parsed = models.normalize_capabilities(
            {
                "lock.living_room_front_door_lock": {
                    "supports_user_management": True,
                    "max_users": 250,
                    "supported_user_types": ["general", "non_access"],
                    "max_user_name_length": 0,
                    "supported_credential_rules": ["single"],
                    "supported_credential_types": {
                        "pin_code": {
                            "num_slots": 250,
                            "min_length": 4,
                            "max_length": 10,
                            "supports_learn": False,
                        }
                    },
                }
            },
            "lock.living_room_front_door_lock",
        )
        self.assertTrue(parsed["supports_user_management"])
        self.assertEqual(parsed["max_users"], 250)
        self.assertEqual(models.pin_limits(parsed), (4, 10))
        self.assertEqual(parsed["supported_user_types"], ["general", "non_access"])

    def test_empty_users_response(self):
        users = models.normalize_users_response(
            {"lock.living_room_front_door_lock": {"max_users": 250, "users": []}},
            "lock.living_room_front_door_lock",
        )
        self.assertEqual(users["max_users"], 250)
        self.assertEqual(users["users"], [])

    def test_users_response_removes_plaintext_pin_data(self):
        users = models.normalize_users_response(
            {
                "lock.living_room_front_door_lock": {
                    "max_users": 250,
                    "users": [
                        {
                            "user_id": 1,
                            "user_name": "",
                            "active": True,
                            "user_type": "general",
                            "credential_rule": "single",
                            "credentials": [{"type": "pin_code", "slot": 1, "data": "012345"}],
                        }
                    ],
                }
            },
            "lock.living_room_front_door_lock",
        )
        credential = users["users"][0]["credentials"][0]
        self.assertNotIn("data", credential)
        self.assertTrue(credential["has_data"])
        self.assertEqual(users["users"][0]["pin_status"], const.PIN_STATUS_SET)
        self.assertFalse(models.contains_plaintext_secret(users))

    def test_reconcile_creates_metadata_for_first_permanent_user(self):
        timestamp = "2026-06-28T00:00:00+00:00"
        users_response = {
            "max_users": 250,
            "users": [
                {
                    "user_id": 1,
                    "active": True,
                    "user_type": "general",
                    "credential_rule": "single",
                    "credential_slot": 1,
                    "pin_status": "set",
                    "credentials": [{"type": "pin_code", "slot": 1}],
                }
            ],
        }
        metadata = models.reconcile_metadata_with_lock_users({}, users_response, timestamp)
        self.assertEqual(metadata["1"]["user_id"], 1)
        self.assertTrue(metadata["1"]["active"])
        self.assertEqual(metadata["1"]["pin_status"], const.PIN_STATUS_SET)
        self.assertEqual(metadata["1"]["credential_slot"], 1)

    def test_missing_lock_user_is_marked_needs_sync(self):
        metadata = {
            "2": {
                "user_id": 2,
                "display_name": "Guest",
                "pin_status": "set",
                "active": True,
            }
        }
        reconciled = models.reconcile_metadata_with_lock_users(metadata, {"max_users": 250, "users": []})
        self.assertFalse(reconciled["2"]["lock_user_present"])
        self.assertEqual(reconciled["2"]["pin_status"], const.PIN_STATUS_NEEDS_SYNC)
        self.assertTrue(reconciled["2"]["needs_attention"])

    def test_temporary_schedule_actions(self):
        now = datetime(2026, 6, 28, 12, 0, tzinfo=timezone.utc)
        user = {
            "schedule_type": "temporary_date_range",
            "active": False,
            "start_datetime": "2026-06-28T11:00:00+00:00",
            "end_datetime": "2026-06-28T13:00:00+00:00",
        }
        self.assertEqual(models.scheduled_action(user, now), "activate")
        user["active"] = True
        self.assertEqual(models.scheduled_action(user, now), "none")
        later = datetime(2026, 6, 28, 14, 0, tzinfo=timezone.utc)
        self.assertEqual(models.scheduled_action(user, later), "expire")

    def test_contractor_schedule_window(self):
        models.set_local_timezone("UTC")
        now = datetime(2026, 6, 29, 15, 0, tzinfo=timezone.utc)
        user = {
            "schedule_type": "contractor",
            "active": False,
            "start_datetime": "2026-06-28T00:00:00+00:00",
            "end_datetime": "2026-07-01T00:00:00+00:00",
            "allowed_days": ["mon"],
            "allowed_start_time": "14:00",
            "allowed_end_time": "16:00",
        }
        self.assertEqual(models.scheduled_action(user, now), "activate")
        outside = datetime(2026, 6, 29, 17, 0, tzinfo=timezone.utc)
        user["active"] = True
        self.assertEqual(models.scheduled_action(user, outside), "deactivate")

    def test_contractor_window_uses_local_time_not_utc(self):
        # Mon 08:00-17:00 Pacific. 16:00 UTC Monday is 08:00 PDT -> inside.
        # 01:00 UTC Tuesday is 18:00 PDT Monday -> outside (v0.1.x said inside).
        models.set_local_timezone("America/Los_Angeles")
        try:
            user = {
                "schedule_type": "contractor",
                "active": False,
                "start_datetime": "2026-06-28T00:00:00+00:00",
                "end_datetime": "2026-07-10T00:00:00+00:00",
                "allowed_days": ["mon"],
                "allowed_start_time": "08:00",
                "allowed_end_time": "17:00",
            }
            inside = datetime(2026, 6, 29, 16, 0, tzinfo=timezone.utc)
            self.assertEqual(models.scheduled_action(user, inside), "activate")
            user["active"] = True
            evening = datetime(2026, 6, 30, 1, 0, tzinfo=timezone.utc)
            self.assertEqual(models.scheduled_action(user, evening), "deactivate")
        finally:
            models.set_local_timezone("UTC")

    def test_missing_user_stays_flagged_across_refreshes(self):
        metadata = {"7": {"user_id": 7, "pin_status": "set", "schedule_type": "temporary_date_range"}}
        empty = {"max_users": 250, "users": []}
        first = models.reconcile_metadata_with_lock_users(metadata, empty)
        second = models.reconcile_metadata_with_lock_users(first, empty)
        self.assertTrue(first["7"]["needs_attention"])
        self.assertTrue(second["7"]["needs_attention"])
        self.assertEqual(models.scheduled_action(second["7"]), "none")

    def test_expired_user_is_not_expired_again(self):
        user = {
            "schedule_type": "temporary_date_range",
            "active": False,
            "lock_user_present": False,
            "pin_status": "not_set",
            "end_datetime": "2026-01-01T00:00:00+00:00",
        }
        self.assertEqual(models.scheduled_action(user), "none")

    def test_duplicate_code_event(self):
        self.assertTrue(models.is_duplicate_code_event({"type": 6, "event": 15}))
        self.assertTrue(models.is_duplicate_code_event({"event_label": "New user code not added due to duplicate code"}))
        self.assertFalse(models.is_duplicate_code_event({"event_label": "Keypad unlock operation"}))

    def test_one_time_user_expires_after_use_flag(self):
        user = {"schedule_type": "one_time", "active": True, "one_time_used": True}
        self.assertEqual(models.scheduled_action(user), "expire")

    def test_event_mapping(self):
        event = {
            "event_label": "Keypad unlock operation",
            "parameters": {"userId": 4},
        }
        self.assertEqual(models.extract_user_id_from_event(event), 4)
        self.assertTrue(models.is_keypad_unlock_event(event))


if __name__ == "__main__":
    unittest.main()
