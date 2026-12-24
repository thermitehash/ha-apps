# Decisions (noise meter)

- 2026-12-21: ESPHome's own `sound_level` sensor (RMS and peak dBFS) instead
  of a third-party sound-meter component: no external component to track,
  and certification isn't needed. Shifted by +116 dB (the SPM1423
  microphone reads -22 dBFS at 94 dB SPL) plus a per-device Calibration
  offset. No A-weighting.
- 2026-12-21: The LED is decided on the device, not by a Home Assistant
  automation, so the light keeps working if Home Assistant or Wi-Fi is down
  and reacts within a second.
- 2026-12-21: Home Assistant gets a 5 s average and a 5 s peak, not every
  half-second reading, to keep history small.
- 2026-12-21: A colour change needs two readings in a row (1 s); default
  limits 60 dB (getting loud) and 70 dB (too loud), both adjustable from
  Home Assistant and kept across restarts.
- 2026-12-21: The button toggles the light by hand; the light is on by
  default after a restart unless it was switched off.
- 2026-12-22: Hourly history card is a small custom card rather than the
  built-in statistics graph, which can't colour bars by value. It reads
  hourly `max` long-term statistics of Sound peak (kept forever) and the
  limit numbers live, so new limits recolour old hours too.
- 2026-12-22: The live gauge is part of the hourly card (`gauge: true`),
  not HA's built-in gauge card: the built-in gauge's severity colours are
  fixed numbers in the card config, so they wouldn't follow the meter's
  limit numbers. One card also lets the dial sit above the chart on a phone
  and beside it on a wide screen without a layout card.
- 2026-12-22: The hourly chart no longer squeezes the whole window into the
  card width (at 14 days on a phone that is under 1 px per hour, and a new
  meter's first hours were slivers at the edge). It starts at the first
  hour on record, gives each hour 8-28 px and scrolls sideways when full,
  pinned to the newest hour unless the reader swipes back.
- 2026-12-22 (Heather OK'd): The hourly chart plots the hourly max of Sound
  level (5 s average), not Sound peak. A quiet room's 5 s peak already sits
  at 60-64 dB, at the default "Getting loud" limit, so empty hours showed
  amber while the light (which follows the averaged level) stayed green.
  Sound peak is still recorded; the card accepts it via `entity`.
- 2026-12-22 (Heather asked): Each hourly bar is the hour's loudest
  5-minute average of Sound level. The loudest 5 s average still made calm
  hours amber (a door or a laugh is enough). HA keeps 5-minute statistics
  only for the recorder's keep period, so a Statistics helper (rolling
  5-minute linear average) records the value and its hourly max lands in
  long-term statistics, kept indefinitely. No mark for the loudest moment
  (Heather: "No dots").
- 2026-12-22: Hours before that helper existed are backfilled from Sound
  level's fixed 5-minute statistics blocks; these can read slightly lower
  than the helper's rolling average. Where both exist for an hour, the card
  shows the higher.
- 2026-12-24 (Heather asked, "Just great room tv"): TV marks come from a
  0/100 template sensor of media_player.great_room_tv (the Android TV
  media player flaps to unavailable; the TV one is a clean on/off), so the
  hourly mean lands in long-term statistics and survives the recorder purge.
  Off-like states: off, standby, unavailable, unknown. An hour is marked when
  the TV was on 30 s or more. Earlier hours are filled from the media
  player's state history. The marks are a band one slot wide per hour, so a
  run of TV hours reads as one bar rather than dots.
