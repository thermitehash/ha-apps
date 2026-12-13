# Decisions (floor plan dashboard)

- 2026-12-07: A small custom card (one JS file, no build, no HACS dependency)
  instead of picture-elements. Picture-elements needs one hand-placed element
  per device per room; the card finds every Bermuda area sensor itself, stacks
  several devices in one room, and can switch to exact x/y later.
- 2026-12-07: Floor plans are drawn as SVG from coordinates in feet instead of
  image files, so they follow the HA theme in light and dark mode and share
  one coordinate system with the proxy anchors and future trilateration.
- 2026-12-07: This repo is public, so the card holds no house layout. The
  real floors live only in the dashboard config inside Home Assistant (behind
  its login, not in /config/www, which is served without login). The repo
  ships a made-up example house, and screenshots use made-up names.
- 2026-12-07: Rooms are simplified to rectangles (about ±1 ft); closets and
  hallways are merged into the room next to them.
- 2026-12-07: Default layout is all three floors stacked (one glance on a
  phone, no taps). `layout: tabs` shows one floor at a time.
- 2026-12-07: Marker colour = owner (from the "Name's" prefix of the device
  name), icon = device kind (Phone Pairing labels Phone / Work phone / Watch /
  Tablet; Car / Trash can also understood; guessed from the name otherwise).
- 2026-12-07: A room with no area of its own can reuse a neighbour's area
  (first room listed wins), and an unnamed room is labelled with its area's
  name, so bedroom labels follow HA renames.
- 2026-12-07: Unknown / unavailable / away sensors are listed under "Not on
  the plan" instead of being hidden.
- 2026-12-07: Lives in ha-apps (dashboards/floor-plan/) next to the BLE
  presence configs it depends on, rather than a new repo.
- 2026-12-07: Marker icons chosen by Heather from a sheet of options:
  Phone mdi:cellphone, Work phone mdi:briefcase, Watch mdi:watch-variant,
  Tablet mdi:tablet, Car mdi:car, Trash can mdi:trash-can-outline,
  Recycling mdi:recycle. Phone Pairing uses the same set.
- 2026-12-07: "Still" ring (Heather asked): dashed ring in the owner's colour
  when a device hasn't moved for 15 min (`still_after`): no room change and
  the median of its Bermuda distance shifted under 8 ft (`move_threshold`)
  between thirds of the window, the same "worn/moving" rule as Phone Pairing.
  Raw max-min was rejected: on Woodbine (one proxy far away) a watch's
  distance jumped 19-65 ft within 30 min.
  Distance history comes from the recorder, refreshed once a minute.
- 2026-12-08: Room settle (Heather: "hysteresis needs some work"; her
  a tablet flipped between two rooms 300 times in 12 h with only
  two far-apart scanners). Bermuda has no dwell setting, so the card shows
  the room with the most time in the last `settle` minutes (default 10;
  ties go to the newest state), from the recorder, refreshed once a minute.
  Majority-of-window was chosen over "new room must hold N minutes" because
  a flip-flopping device never holds any room for N minutes.
- 2026-12-08: The distance sensor is looked up on the area sensor's device
  when `<name>_distance` doesn't exist (HA had named one `_distance_2`, so
  the still ring was falling back to room changes only).
- 2026-12-08: Settle is a stopgap (Heather: reconsider and remove once the
  room proxies are in, if no longer needed). To revert: `settle: 0` in the
  card config. The same evening Bermuda's global `smoothing_samples` was
  raised from 20 (default) to 40 for the same reason; revert by setting it
  back to 20 (Bermuda > Configure > Global settings). Keep the distance
  sensor lookup either way.
- 2026-12-08: Stacks (Heather asked): one marker per owner per room with a
  count badge; devices without an owner stay single. Top icon in presence
  order (Heather): worn watch > personal phone > work phone > tablet; a
  still (not worn) watch ranks last. Tapping a stack opens the top device;
  every device is still listed under the plan.
- 2026-12-08: Tapping a stack fans its devices out in a ring (Heather asked);
  tapping a fanned device opens its info and leaves the fan open so the next
  one can be checked; tapping anywhere else, in or outside the card, restacks.
- 2026-12-08: Marker spacing in screen pixels (Heather: "Messy" on a phone,
  where a 26 px marker is ~5 ft and 5.6 ft spacing let stacks, rings and
  count badges collide). The card measures the plan's px-per-foot after each
  render (and on resize) and spaces markers 44 px apart, tightening to 38 or
  34 px only when a room would otherwise overflow; markers stay 17 px inside
  the room and above its label. Lighter still ring and stack offset. An open
  fan is pulled inside the plan so it isn't clipped at an outside wall.
- 2026-12-08: Signal details (Heather: hover should show signal strength and
  distance from the room sensor; "anything else useful?"). Added: nearest
  sensor's name, last heard, time in this room, and last room for devices off
  the plan. The same text is a third line in the device list because phones
  have no hover. Signal words: strong >= -65 dBm, fair >= -80, weak below
  (rough indoor BLE bands, not calibrated). Values change every few seconds,
  so they are patched into the existing markers instead of re-rendering,
  which would close an open fan. Distances under 10 shown to 0.1, else whole.

- 0.1.4: owner colours were falling back to the palette for phones, watches
  and tablets because Phone Pairing labels the Private BLE Device device and
  Bermuda's area sensor sits on Bermuda's own device. The card now reads
  config/device_registry/list once and borrows labels from any device sharing
  an identifier (both carry ["private_ble_device", <id>]). Chosen over copying
  labels onto Bermuda devices, which would need redoing for every new phone and
  could make Phone Pairing see two devices per person. The list is admin-only;
  for a non-admin viewer the card falls back to the old behaviour.

- 0.1.5: long-press a room opens its area. "That area card" is read as the
  dashboard view holding that area's Area card (type: area): the card's own
  navigate tap target when set (Woodbine's room cards point at room views),
  else the view it sits on. Found by reading dashboard configs
  (lovelace/dashboards/list + lovelace/config, once per page load) rather than
  a hand-kept map, so new Area cards work without editing the floor plan; a
  room's navigation_path overrides. Hold is 500 ms, cancelled by moving 10 px
  or releasing (watched on window so a redraw mid-press can't leave it armed);
  the click after a hold is swallowed so a long press on a marker doesn't also
  open its info. A room with no Area card shows a toast instead of doing
  nothing silently. Hit-testing is by room polygon in feet, so a press on a
  marker counts for the room under it.
