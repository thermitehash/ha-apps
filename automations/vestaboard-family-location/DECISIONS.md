# Decisions (Vestaboard family location)

- 2026-12-09: An automation, not an app. It's one board message driven by
  person states, and the other Vestaboard features (weather, moon, trash
  night) already share the board through automations and pause helpers. An
  app would add a container to maintain for no gain.
- 2026-12-09: Rebuilds the existing disabled automation in place (same id), so
  its entity id and history are kept.
- 2026-12-09 (Heather): brief takeovers, not a board that stays up, and less
  chatter; hold each takeover 5 minutes (`duration: 300`).
- 2026-12-09: To cut chatter (proposed in project chat, adopted unless Heather
  objects):
  - a change must hold 2 minutes before it posts (GPS flicker);
  - per-person cooldown of 15 minutes, stored in one `input_datetime` per
    person so one person's post never blocks the other's;
  - posts only on leaving home, arriving at a named zone and arriving home;
    no "started driving" trigger and no "left a zone" trigger;
  - quiet 10 PM-6:30 AM, the same window the weather board uses, so the moon
    board is never interrupted;
  - never over trash night (`vestaboard_trash_active`), hazard alerts,
    baseball, power outage or Ninja mode.
- 2026-12-09: Skips when another temporary message (DoorDash) is on the board,
  told apart from its own by the time of its last post (under 5 minutes ago
  = its own, which it may replace).
- 2026-12-09: The two adults only. Family members without a phone they carry
  away from home can't be located; a tablet left at home would always read
  HOME, which says nothing.
- 2026-12-09: Only posts while at least one of the two is home: the board is
  in the great room and nobody would see it otherwise.
- 2026-12-09: Layout: row 1 says what happened, rows 2-3 always show both
  people, so every post is a full snapshot. Colour tiles follow each person's
  Phone Pairing owner colour (nearest Vestaboard colour); the old automation
  had them swapped against its own notes.
- 2026-12-09: Outside every zone reads `AWAY`. The old `TRAVLNG` needed a
  phone activity sensor; one of the two no longer exists, and driving is not a
  trigger any more.
- 2026-12-09: Private zones (for example medical appointments) go in
  `hidden_zones`:
  arriving there never posts, and the person reads `AWAY`, because the board
  is in a shared room guests see.
- 2026-12-09: This repo is public, so the YAML here uses made-up people and
  zones. The real config, with the house's zone names, lives only in Home
  Assistant.
- 2026-12-10 (Heather): rows are a colour square + first initial, so the place
  gets 12 cells instead of 6-8. Row 1 keeps the full name.
- 2026-12-10 (Heather): match the current location to a calendar event. Match
  rule: the event overlaps now ±30 min, and its location text contains the
  phone's geocoded street name (direction and suffix dropped: "W South Side
  Dr" → "SOUTH SIDE") and the same ZIP code or town. The house number is not
  compared (geocoding is off by a few numbers; a hotel at 3205 read as 3207).
  ZIP alone was rejected: an all-day event elsewhere in the same ZIP would
  match.
- 2026-12-10: Every listed calendar is searched for both people. The match
  needs the person's own phone on the event's street, so which calendar an
  event is on doesn't matter.
- 2026-12-10: Event beats zone name (it says more), but HOME and hidden zones
  beat events.
- 2026-12-10 (Heather): show the event's place, never its title. Place =
  the location's name when the location starts with one (text before the
  first comma, line break or " - "), else what follows the last " at " in the
  title ("Reservation at Residence Inn"), else the town. Whole words up to 12
  cells.
- 2026-12-10: Events whose title or location contains a `private_words` entry (doctor,
  appointment, therapy, clinic…) are never shown; the row shows the town.
- 2026-12-10: Outside every zone and event the row shows the town from the
  geocoded address instead of `AWAY`; `AWAY` is left for no address at all.
- 2026-12-10: New trigger: the phone's geocoded address unchanged for 2 min
  while the person is away. It posts only when that address matches an event,
  so driving through town doesn't post.
- 2026-12-10: `who` doesn't read `who_id`: Home Assistant stores a
  `variables:` block sorted by key, so `who` would render before `who_id`.
- 2026-12-10 (Heather): deployed with the automation left off until she turns
  it on.
- 2026-12-17: the header's centring pad is the blank tile code `{0}`, not a
  space. Home Assistant trims leading whitespace from a rendered template, so a
  leading space was lost and every row shifted one cell left (colour squares
  ended up at the end of the row above).
