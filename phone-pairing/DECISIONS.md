# Phone Pairing: decisions made without asking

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
