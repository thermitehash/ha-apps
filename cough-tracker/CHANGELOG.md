# Changelog

## 0.1.6

- The **Cough detection** switch always takes effect. A camera stream that
  wouldn't stop could freeze the room: the switch stayed on, and the room
  kept listening after its door opened. Stopping now waits at most
  10 seconds for the stream, then leaves it to end itself without
  counting anything more.
- Switch commands are handled beside the MQTT connection, so a slow
  command never holds up the next one.
- Each switch command is logged.

## 0.1.5

- Rides out a slow Home Assistant: when the door, shade or sound machine
  can't be read for a moment, the last read (up to 1 minute old) is used
  instead of pausing the room. After a minute without an answer the room
  stops listening, as before.

## 0.1.4

- Setup page: each room starts with **Choose a room**, a dropdown of your
  Home Assistant areas. The rest of the room is greyed out until then.
  The camera, microphone and condition dropdowns then list that area's
  devices only, with **Show all rooms** for one assigned elsewhere.
- The room's Cough Tracker device (and its sensors) is put in that area at
  each start. Existing sensors keep their names and entity IDs.
- Rooms without a camera: listen through an ESPHome microphone, an
  M5Stack ATOM Echo or a Home Assistant Voice (packages in
  `esphome/cough-mic/`). The app switches the device's stream on only
  while the room is listening; the sound arrives on UDP port 41200.
- Setup page: **Camera / Microphone / RTSP** choice, a microphone
  dropdown, and the optional **Once started, keep listening while**
  conditions (dropdowns, with live state).
- The app registers the cough graph card itself: it appears as "Cough
  graph" in the card picker, with a room dropdown in its editor. A copy
  added by hand earlier is replaced in place, never loaded twice.
- Setup page in the sidebar (Open Web UI): add and edit rooms without typing
  entity IDs. Cameras and every gate device are dropdowns (with a filter
  box), and so is the state; door and window sensors read "Closed (off)".
- Live check: each condition shows the device's state right now, and the
  room says whether it would be listening.
- Save validates exactly like start-up, writes the app's options (the
  Configuration tab shows the same values) and restarts the app. A saved
  RTSP address is never shown or sent to the browser.
- A room with a mistake no longer stops the app: the setup page stays up
  so it can be fixed there.

## 0.1.3

- New optional per-room **keep_listening** conditions: the full gate is
  still needed to start, but once a night or nap has started it keeps
  listening while these hold (e.g. until the door opens), even after the
  sound machine turns off. A door check-in still pauses it as before; the
  night ends, and the morning summary is sent, when the door has been open
  for the pause grace (10 minutes).
- New **Cough detection** switch per room: off never listens; switching
  it off mid-session ends it at once. Remembered across restarts. The
  example dashboard card has it at the top.
- Morning summary: after several quiet nights in a row (default 3 nights
  at or under 1 cough an hour), you (not the group) also get a suggestion
  to switch detection off. New inputs *Quiet nights* (0 = never) and
  *Quiet night rate*.
- Morning summary no longer re-sends last night's report when the app or
  Home Assistant restarts (the sensor coming back from unavailable is not a
  new night).

## 0.1.2

- Morning summary blueprint can send the same report to a group
  automatically when a night ends: new input *Group notify actions*
  (comma-separated). Leave it empty to keep the report to yourself.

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
