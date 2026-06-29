# Kwikset Lock Manager Frontend

Add this file as a Lovelace resource:

```yaml
url: /local/kwikset_lock_manager/kwikset-lock-manager-card.js?v=1
type: module
```

Then add the card:

```yaml
type: custom:kwikset-lock-manager-card
lock_entity: lock.living_room_front_door_lock
title: Front Door Lock Manager
```

The card talks to the `kwikset_lock_manager` custom integration over Home Assistant's WebSocket API. It never displays saved PINs and does not log PINs to the browser console.
