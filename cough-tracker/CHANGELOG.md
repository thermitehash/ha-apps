# Changelog

## 0.1.2

- Morning summary blueprint can share the report with a group: by default
  your summary arrives with a **Send to group** button (live for 12 hours);
  or send to the group every time, or never. New inputs: group notify
  actions (comma-separated) and share mode. Same counts-only text as yours.

## 0.1.1

- Coughs per 10 minutes for the current session (`slots`, `slot_start`,
  `slot_minutes`, `gaps`, `updated` attributes on the coughs sensor), slots
  aligned to the clock at :00, :10, :20.
- New live chart card, `dashboards/cough-graph-card.js`: one bar per 10
  minutes, time on the x-axis from the start of the session to now, so the
  axis grows through the night. Paused time is shaded.

## 0.1.0

- First release. Counts coughs from a camera's microphone with the YAMNet
  sound model on the Home Assistant host, per room, only while that room's
  gate conditions all hold. No audio or video is recorded or stored: only
  cough times and counts.
- Per room: listening status, coughs this session, coughs in the last hour,
  coughing episodes, longest quiet stretch, last cough, plus last night's
  and last nap's totals (with the last 14 as attributes) for trends.
- Morning summary blueprint and a dashboard card.
