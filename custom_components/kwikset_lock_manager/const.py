"""Constants for Kwikset Lock Manager."""

from __future__ import annotations

DOMAIN = "kwikset_lock_manager"
NAME = "Kwikset Lock Manager"
VERSION = "0.2.0"

STORAGE_KEY = DOMAIN
STORAGE_VERSION = 1

CONF_LOCK_ENTITY_ID = "lock_entity_id"
CONF_BATTERY_ENTITY_ID = "battery_entity_id"
CONF_DOOR_SENSOR_ENTITY_ID = "door_sensor_entity_id"
CONF_NOTIFY_SERVICE = "notify_service"

DEFAULT_LOCK_ENTITY_ID = "lock.living_room_front_door_lock"
DEFAULT_BATTERY_ENTITY_ID = "sensor.living_room_front_door_lock_battery_level"

ATTR_CONFIG_ENTRY_ID = "config_entry_id"
ATTR_USER_ID = "user_id"
ATTR_DISPLAY_NAME = "display_name"
ATTR_CATEGORY = "category"
ATTR_USER_TYPE = "user_type"
ATTR_CREDENTIAL_RULE = "credential_rule"
ATTR_CREDENTIAL_SLOT = "credential_slot"
ATTR_PIN = "pin"
ATTR_CONFIRM_PIN = "confirm_pin"
ATTR_ACTIVE = "active"
ATTR_SCHEDULE_TYPE = "schedule_type"
ATTR_START_DATETIME = "start_datetime"
ATTR_END_DATETIME = "end_datetime"
ATTR_ALLOWED_DAYS = "allowed_days"
ATTR_ALLOWED_START_TIME = "allowed_start_time"
ATTR_ALLOWED_END_TIME = "allowed_end_time"
ATTR_EXPIRATION_BEHAVIOR = "expiration_behavior"
ATTR_NOTES = "notes"
ATTR_METADATA = "metadata"

SERVICE_REFRESH_CAPABILITIES = "refresh_capabilities"
SERVICE_REFRESH_USERS = "refresh_users"
SERVICE_CREATE_OR_UPDATE_USER = "create_or_update_user"
SERVICE_SET_PIN = "set_pin"
SERVICE_ACTIVATE_USER = "activate_user"
SERVICE_DEACTIVATE_USER = "deactivate_user"
SERVICE_DELETE_CREDENTIAL = "delete_credential"
SERVICE_DELETE_USER = "delete_user"
SERVICE_CREATE_TEMPORARY_USER = "create_temporary_user"
SERVICE_EXTEND_TEMPORARY_USER = "extend_temporary_user"
SERVICE_EXPIRE_USER_NOW = "expire_user_now"
SERVICE_RECONCILE_SCHEDULES = "reconcile_schedules"
SERVICE_EXPORT_METADATA = "export_metadata"
SERVICE_IMPORT_METADATA = "import_metadata"

ZWAVE_DOMAIN = "zwave_js"
ZWAVE_GET_CREDENTIAL_CAPABILITIES = "get_credential_capabilities"
ZWAVE_GET_USERS = "get_users"
ZWAVE_INVOKE_CC_API = "invoke_cc_api"
ZWAVE_SET_USER = "set_user"
ZWAVE_SET_CREDENTIAL = "set_credential"
ZWAVE_DELETE_CREDENTIAL = "delete_credential"
ZWAVE_DELETE_USER = "delete_user"
ZWAVE_DELETE_ALL_CREDENTIALS = "delete_all_credentials"
ZWAVE_DELETE_ALL_USERS = "delete_all_users"
ZWAVE_USER_CODE_COMMAND_CLASS = 99
ZWAVE_USER_STATUS_ENABLED = 1
ZWAVE_USER_STATUS_DISABLED = 2
ZWAVE_SET_LOCK_USERCODE = "set_lock_usercode"
ZWAVE_CLEAR_LOCK_USERCODE = "clear_lock_usercode"
ZWAVE_GET_LOCK_USERCODE = "get_lock_usercode"

# How the lock stores users and PINs.
# split: User Credential CC style; users and credentials are written separately.
# combined: legacy User Code CC (e.g. Kwikset 918); a user exists only while its
# slot holds a PIN, so "inactive" cannot be represented without the PIN.
STORAGE_MODE_UNKNOWN = "unknown"
STORAGE_MODE_SPLIT = "split"
STORAGE_MODE_COMBINED = "combined"

# Consecutive scheduled-action failures before the scheduler stops retrying a
# user until someone acts on it (saves lock battery and log noise).
MAX_SCHEDULE_FAILURES = 3

# Read-back verification after a combined user/PIN write.
VERIFY_ATTEMPTS = 3
VERIFY_DELAY_SECONDS = 2.0

FRONTEND_URL_BASE = "/kwikset_lock_manager_static"
FRONTEND_CARD_FILENAME = "kwikset-lock-manager-card.js"

USER_TYPE_GENERAL = "general"
USER_TYPE_NON_ACCESS = "non_access"
SUPPORTED_USER_TYPES = [USER_TYPE_GENERAL, USER_TYPE_NON_ACCESS]

CREDENTIAL_RULE_SINGLE = "single"
CREDENTIAL_TYPE_PIN_CODE = "pin_code"

PIN_STATUS_SET = "set"
PIN_STATUS_NOT_SET = "not_set"
PIN_STATUS_UNKNOWN = "unknown"
PIN_STATUS_NEEDS_SYNC = "needs_sync"

SCHEDULE_PERMANENT = "permanent"
SCHEDULE_TEMPORARY = "temporary_date_range"
SCHEDULE_ONE_TIME = "one_time"
SCHEDULE_CONTRACTOR = "contractor"
SCHEDULE_DISABLED = "disabled"
SCHEDULE_TYPES = [
    SCHEDULE_PERMANENT,
    SCHEDULE_TEMPORARY,
    SCHEDULE_ONE_TIME,
    SCHEDULE_CONTRACTOR,
    SCHEDULE_DISABLED,
]

SCHEDULE_STATUS_PERMANENT = "permanent"
SCHEDULE_STATUS_PENDING = "pending_activation"
SCHEDULE_STATUS_ACTIVE_TEMPORARY = "active_temporary"
SCHEDULE_STATUS_EXPIRED = "expired"
SCHEDULE_STATUS_DISABLED = "disabled"
SCHEDULE_STATUS_NEEDS_ATTENTION = "needs_attention"
SCHEDULE_STATUS_OUTSIDE_WINDOW = "outside_window"

EXPIRATION_DEACTIVATE = "deactivate_user"
EXPIRATION_DELETE_CREDENTIAL = "delete_credential"
EXPIRATION_DELETE_USER = "delete_user"
EXPIRATION_BEHAVIORS = [
    EXPIRATION_DEACTIVATE,
    EXPIRATION_DELETE_CREDENTIAL,
    EXPIRATION_DELETE_USER,
]

CATEGORY_FAMILY = "Family"
CATEGORY_PERMANENT = "Permanent"
CATEGORY_TEMPORARY_GUEST = "Temporary guest"
CATEGORY_CONTRACTOR = "Contractor"
CATEGORY_CLEANER = "Cleaner"
CATEGORY_HOUSE_SITTER = "House sitter"
CATEGORY_EMERGENCY = "Emergency/neighbor"
CATEGORY_OTHER = "Other"
CATEGORIES = [
    CATEGORY_FAMILY,
    CATEGORY_PERMANENT,
    CATEGORY_TEMPORARY_GUEST,
    CATEGORY_CONTRACTOR,
    CATEGORY_CLEANER,
    CATEGORY_HOUSE_SITTER,
    CATEGORY_EMERGENCY,
    CATEGORY_OTHER,
]

DEFAULT_KWIKSET_918_CAPABILITIES = {
    "source": "kwikset_918_default",
    "supports_user_management": True,
    "max_users": 250,
    "supported_user_types": [USER_TYPE_GENERAL, USER_TYPE_NON_ACCESS],
    "max_user_name_length": 0,
    "supported_credential_rules": [CREDENTIAL_RULE_SINGLE],
    "supported_credential_types": {
        CREDENTIAL_TYPE_PIN_CODE: {
            "num_slots": 250,
            "min_length": 4,
            "max_length": 10,
            "supports_learn": False,
        }
    },
}

DEFAULT_SETTINGS = {
    "permanent_user_range": [1, 9],
    "emergency_user_range": [10, 19],
    "temporary_user_range": [20, 49],
    "advanced_user_range": [50, 250],
    "default_pin_length": 6,
    "default_expiration_behavior": EXPIRATION_DEACTIVATE,
    "auto_refresh_interval_seconds": 300,
    "schedule_reconcile_interval_seconds": 300,
    "notifications_enabled": False,
    "audit_log_enabled": True,
    "advanced_fallback_enabled": False,
    "destructive_actions_enabled": False,
}

DELETE_ALL_CONFIRMATION = "DELETE ALL LOCK USERS"

MAX_AUDIT_EVENTS = 500
