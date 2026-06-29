# Kwikset Lock Manager for Home Assistant

Custom Home Assistant integration and Lovelace card for managing a Kwikset 918 Z-Wave lock through Home Assistant's native Z-Wave JS actions.

This is the better fit for your prompt than a YAML-only package because the lock cannot store user names, notes, categories, or schedules. The integration stores only local metadata and uses the lock as the source of truth for users and credentials.

## Target Environment

- Home Assistant Core: 2026.6.4 or newer in the 2026.6 line
- Home Assistant OS: 18.0
- Integration dependency: Z-Wave JS
- Lock entity: `lock.living_room_front_door_lock`
- Battery entity: `sensor.living_room_front_door_lock_battery_level`

## Your Lock Capabilities

The Kwikset 918 response you provided is built in as a safe first-run fallback. Live Z-Wave JS refreshes replace it.

- User management: supported
- Max users: 250
- User names on lock: not supported
- Supported user types: `general`, `non_access`
- Credential rule: `single`
- Credential type: `pin_code`
- PIN slots: 250
- PIN length: 4 to 10 digits
- Learn/enroll mode: not supported

Unsupported features are intentionally hidden or disabled: password credentials, RFID, NFC, biometrics, dual/triple rules, lock-native schedules, expiring users, disposable users, duress users, and programming users.

## Files

```text
custom_components/kwikset_lock_manager/
www/kwikset_lock_manager/
tests/
```

## Installation

1. Copy `custom_components/kwikset_lock_manager` to:

   ```text
   /config/custom_components/kwikset_lock_manager
   ```

2. Copy `www/kwikset_lock_manager` to:

   ```text
   /config/www/kwikset_lock_manager
   ```

3. Restart Home Assistant.

4. Go to **Settings > Devices & services > Add integration** and add **Kwikset Lock Manager**.

5. Use these values:

   ```yaml
   lock_entity_id: lock.living_room_front_door_lock
   battery_entity_id: sensor.living_room_front_door_lock_battery_level
   door_sensor_entity_id:
   notify_service:
   ```

## Dashboard Resource

Add the frontend resource in **Settings > Dashboards > Resources**:

```yaml
url: /local/kwikset_lock_manager/kwikset-lock-manager-card.js?v=1
type: module
```

If your browser keeps an old copy after updates, bump the version query string, for example `?v=2`.

## Lovelace Card

```yaml
type: custom:kwikset-lock-manager-card
lock_entity: lock.living_room_front_door_lock
title: Front Door Lock Manager
```

## First-Use Checklist

1. Open the dashboard card.
2. Select **Capabilities** to confirm the live lock response.
3. Select **Refresh users**.
4. If users are empty, select **Create first permanent user**.
5. Use user ID `1`, category `Family`, user type `general`, credential rule `single`, and a 4 to 10 digit PIN.
6. Confirm the user appears after refresh.
7. Test the PIN at the lock.
8. Leave **Destructive actions enabled** off until you intentionally need delete buttons.

## Temporary Access

Temporary, one-time, and contractor schedules are Home Assistant-enforced because this lock only reports `general` and `non_access` user types.

- Before a future start time, the integration creates the user inactive so the PIN is already on the lock but cannot unlock.
- At the start time, the integration activates the user.
- At the end time, the integration applies the selected expiration behavior: deactivate user, delete credential, or delete user.
- The scheduler reconciles on startup and every 5 minutes.

Home Assistant must be running and connected to the lock for exact schedule transitions.

## Security Notes

- PINs are passed only to Z-Wave JS actions.
- PINs are not saved in Home Assistant storage.
- PINs are not returned to the frontend after a save.
- `zwave_js.get_users` responses are sanitized before storage so credential `data` is removed.
- Browser console logging is not used.
- Unlock, delete credential, delete user, and expire-now actions require confirmation in the card.
- Delete credential and delete user actions are blocked until **Destructive actions enabled** is turned on in the card's Diagnostics > Configuration section.

## Services

Registered under `kwikset_lock_manager`:

```yaml
kwikset_lock_manager.refresh_capabilities
kwikset_lock_manager.refresh_users
kwikset_lock_manager.create_or_update_user
kwikset_lock_manager.set_pin
kwikset_lock_manager.activate_user
kwikset_lock_manager.deactivate_user
kwikset_lock_manager.delete_credential
kwikset_lock_manager.delete_user
kwikset_lock_manager.create_temporary_user
kwikset_lock_manager.extend_temporary_user
kwikset_lock_manager.expire_user_now
kwikset_lock_manager.reconcile_schedules
kwikset_lock_manager.export_metadata
kwikset_lock_manager.import_metadata
```

## Backup and Rollback

To back up metadata, open **Diagnostics** in the card and choose **Export metadata**.

To roll back:

1. Remove the dashboard card from your dashboard.
2. Remove the dashboard resource.
3. Delete `/config/custom_components/kwikset_lock_manager`.
4. Delete `/config/www/kwikset_lock_manager`.
5. Restart Home Assistant.

This does not delete users from the physical lock. Use the card or Z-Wave JS actions before rollback if you want lock users removed.

## Troubleshooting

- Service call fails: Confirm the Z-Wave JS integration is loaded and the lock entity is available.
- User not created: Refresh capabilities, then check that the user ID is 1 to 250.
- PIN rejected: Use digits only and quote leading-zero PINs when calling services manually.
- User does not appear after refresh: Wake the lock, wait for Z-Wave communication, then refresh users again.
- Temporary user did not activate: Confirm Home Assistant was online at the start time and run **Sync schedules**.
- Temporary user did not expire: Run **Sync schedules** and check the expiration behavior.
- Lock unreachable: Check Z-Wave JS node health and battery.
- Z-Wave node unavailable: Heal or wake the node from Z-Wave JS tools.
- Lock jammed: Clear the physical jam, then refresh lock state.
- User ID not present in event: Some Z-Wave event payloads omit user ID. The event is still logged.
- Existing code not mapped to metadata: Refresh users, then edit the discovered user row to add display name and category.
- Browser cache issue: Bump the resource query string, for example `?v=2`, then reload the dashboard.

## GitHub Hosting

Create a new GitHub repository and push this folder as-is. For manual installs, users copy the two install folders listed above. If you later publish through HACS, keep the backend integration and frontend card installation notes separate because HACS custom integrations do not automatically place files in `/config/www`.

## Development Test Harness

The `tests` folder covers the pure safety and scheduling logic without requiring a Home Assistant runtime.

```powershell
python -m unittest discover -s tests
```
