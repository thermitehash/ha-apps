# Phone Pairing: decisions made without asking

## 0.3.5

1. **"Live" = moved in the last 15 minutes**, the same window the room logic
   uses to call a watch "worn" (Heather: 10 to 15 minutes), so the page and
   the room rule agree. A device Bermuda can't hear is never live.
2. **Live look** (Heather: "slightly shade the bar with the person's
   colour"): the row is tinted 14% with the owner's colour (green for
   Nobody) and the "moved …" text turns bold in the normal text colour.

## 0.3.4

1. **"Moved" = last room change**, from Bermuda's Area sensor (the same
   signal the worn-watch rule will use). Signal-strength jitter isn't
   counted as movement. With only two Bluetooth listeners today, rooms are
   coarse, so "moved" is too until the room proxies are in.
2. **Short form under the pill** ("moved 12m", "not seen 10h") keeps each
   row two lines at 390 px.
3. **Stale beacons are hidden, not deleted**: unavailable over 7 days.
   They come back if heard again. Nothing is removed from Home Assistant.

## 0.3.3

1. **Car is only for iBeacon devices, and an iBeacon is only ever a car.**
   Private BLE devices (phones, watches, iPads) can't be Car, and the kind
   select is fixed to Car for a beacon. Keeps the two integrations apart.
2. **Claiming is explicit.** The iBeacon integration also finds other
   people's beacons, so beacons are listed under "Car beacons" and only
   become cars when someone taps **It's a car**; nothing is assigned
   automatically by name.
3. **Remove for a car only takes the labels off.** Deleting the device
   would remove it from the iBeacon integration (its config entry covers
   every beacon), which isn't what "not a car" means.
4. **No one-car-per-driver warning.** Two cars per driver is normal.
5. **Driver, not owner**, in the car form's wording; stored the same way
   (owner label) so the floor plan reads one field.

## 0.3.2

1. **Icons are Material Design Icons paths** (Heather's picks, shared with
   the floor plan dashboard), inlined in the page: no icon font download
   through ingress. Replaces 0.3.1's hand-drawn icons (0.3.1 decision 1).
2. **Remove moved behind the pencil** (inside the edit form). It's rare and
   destructive, so it shouldn't sit on every row.
3. **The New section keeps full cards**: a new device needs the whole form
   anyway.
4. **"Required fields on add" read as kind + owner (and colour when the
   owner has none)**; name was already required. Owner is required but
   "Nobody (shared device)" counts as an answer. Editing a named device
   keeps its current values, so nothing new is asked there.
5. **Colour lives on the owner label** (agreed with the floor plan thread),
   from Home Assistant's named label colours, so it shows in HA's own UI and
   needs no extra storage. Known family members get defaults so nobody is
   asked for them; a new person (guest, babysitter) is asked once.
6. **A device that already has an owner** (linked before it was named)
   keeps that owner preselected; only Kind starts at "Choose…".
7. **Car beacons are not in this release.** iBeacon trackers aren't Private
   BLE devices (Remove would delete the wrong integration entry), so a Car
   kind for them is a separate change.

## 0.3.1

1. **Icons are small inline line drawings, not emoji or an icon font.**
   Emoji have no work phone or iPad and look different on every device; an
   icon font would be a download through ingress. Each kind has its own
   pastel colour, with dark-mode versions.
2. **Inside a person's group the card drops "Carried by / Worn by"**: the
   header already says whose it is. The card says kind and role instead.
3. **Groups: people A–Z, then Nobody; devices by kind (phone, work phone,
   watch, iPad), then name.** Only people who own a device get a group.

## 0.3.0

1. **Kind is a Home Assistant label on the device** ("Phone", "Work phone",
   "Watch", "Tablet"), not app storage. The reminder automation, Bermuda dashboards
   and the planned "worn" logic can all read a label; app storage would be
   invisible to them and lost on reinstall. Labels are matched by name (case
   ignored), so one Heather already made called "Watch" is reused, not
   duplicated; the app creates a missing one only when a device is saved with
   that kind.
2. **No kind label → guessed from the name** ("watch" → Watch, "ipad" or
   "tablet" → Tablet, "work" → Work phone, else Phone), both in the app and the automation. So the
   warning for Heather's iPhone + Apple Watch clears on install with no
   action, and nobody has to re-save every device. The card shows "(from its
   name)" until the kind is saved.
3. **Four kinds: Phone, Work phone, Watch, iPad or tablet.** Work phone was
   Heather's ask. Tablet is offered because iPads pair at the station too.
   A work phone can be owned alongside the personal phone without a warning
   (one per kind) and never decides home/away. Name guess: "work" as a
   whole word ("Homework iPad" stays a tablet). No "Other" kind until something else pairs.
4. **One per kind per owner; the rule warns, it never blocks.** Two phones
   is still a valid (if unusual) setup during a phone swap, so Save never
   refuses it.
5. **The phone_dup notification id is unchanged** (`phone_dup_<person>`), so
   an open notice is replaced or dismissed in place by the new automation.
6. **"Worn" detection is not in this release.** It needs Bermuda room
   proxies (not installed yet) to tell a watch moving from one left on a
   charger; see "How a person's location is decided" in DOCS.md.
7. **Only Phone joins `person.device_trackers`; every kind gets an owner
   label** (coordinator design, in line with Heather's rule that only the
   always-carried device decides home/away). Home Assistant's person logic
   prefers any *home* Bluetooth tracker over GPS, so a watch, work phone or
   iPad left at home would pin the person "home". Owner = `Owner: <name>`
   label, found by a `[phone-pairing owner <person id>]` tag in its
   description so renames don't break it.
8. **Migration runs at every app start**, not once: it's idempotent, and it
   also catches a watch someone adds to a person by hand. It only ever
   removes non-phone Private BLE trackers from `device_trackers` and adds
   owner labels; Companion-app trackers and phones are untouched.
9. **Room priority (Heather, 2026-12-08): worn watch > personal phone > work
   phone > iPad.** "Worn" = the watch's Bermuda area or distance changed in
   the last 10–15 minutes. Recorded as `ROOM_PRIORITY` in `service.py` and
   served as `room_priority` in `/api/phones`; the room logic itself waits for
   the Bermuda proxies.
10. **Saving without `kind`** (an older page still open in a tab) leaves the
   device's labels alone instead of resetting them.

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
