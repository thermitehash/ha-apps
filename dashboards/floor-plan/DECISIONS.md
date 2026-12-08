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
  when a device hasn't changed room for 15 min (`still_after`), the same idea
  as "not worn" for watches. Room level only for now, so moving within one
  room doesn't count until x/y positions exist.
