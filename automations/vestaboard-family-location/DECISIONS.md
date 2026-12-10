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
