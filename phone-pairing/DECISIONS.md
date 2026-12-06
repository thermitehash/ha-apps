# Phone Pairing: decisions made without asking

## 0.2.0

1. **Auto-add moved into the app** (Heather asked to replace the token and
   REST commands). The Supervisor token can run the config flow through the
   Supervisor's REST proxy, so nothing secret lives in `secrets.yaml`.
2. **Station entities found by device**, not by name: the event's `device_id`
   → its `button.*refresh_ble_identity` and `text.*ble_device_name`. A second
   station works without settings. The name restored is whatever the text
   entity held before the refresh.
3. **Same timings as the automation** (10 s settle, 30 s × 20 retries) and the
   same notification ids (`irk_capture_failed`, `irk_capture_unverified`), so
   switching over changes nothing you see.
4. **Captures are processed one at a time** (a queue), like the automation's
   `mode: queued`.
5. **A flow that never succeeds is deleted** after the last retry, so no
   half-finished setup lingers in Home Assistant.
6. **Station card controls the ESPHome entities** (switch, text, button) the
   component already exposes; no firmware change. Stations are found by their
   `refresh_ble_identity` button, so a second station shows up on its own.
7. **Advertising is turned back on after a capture** when the component
   switched it off (its `max_captures: 10` per boot); for a permanent station
   that limit is only in the way.
8. The "Name the new phone" reminder stays an automation: it re-creates its
   notifications after every restart, which an app can't see happen.

## 0.1.0

1. **An app, not a dashboard.** Renaming a device and editing a person's
   tracked devices are websocket-only admin commands; no action, script or
   dashboard card can do them, so one page needs a small app with the
   Supervisor token.
2. **Built on the device, no GHCR image.** The image is Python + aiohttp
   only and builds in under a minute on the N2; it avoids a second publish
   pipeline in this repo. Revisit if it grows.
3. **"Paired at" is the device's registry creation time.** Private BLE Device
   creates the device the moment the phone is added, seconds after pairing, so
   it identifies the phone just paired without firmware changes. Reading the
   phone's own name needs a station firmware change; follow-up.
4. **Link = person's `device_trackers`.** Saving removes the device from every
   other person and adds it to the chosen one, so a device has at most one
   carrier. Other trackers on a person (e.g. the Companion app's) are never
   touched.
5. **Remove deletes the Private BLE Device config entry** (one entry per IRK)
   after unlinking. Confirmation dialog first; re-pairing undoes it.
6. **Polling every 10 s**, paused while typing in a new card or editing, so a
   reload never wipes what you typed.
7. **Entity IDs are not renamed** on Save (`device_tracker.private_ble_device_xxxxxx`
   stays): automations that might reference them keep working.
