# Cough Tracker

Counts coughs from a camera's microphone (or a small ESPHome microphone in
a room with no camera), per room, while the room's
conditions hold. Counts only: no audio or video is recorded or stored. A
trend tool, not a medical device.

## Set up a room on the setup page (easiest)

Open **Cough Tracker** in the sidebar (or **Open Web UI** on the app page).
For each room:

1. **Choose the room** from the dropdown of your Home Assistant areas.
   Everything below stays greyed out until you do. The room's Cough Tracker
   device, and all its sensors, are put in that area, and the camera,
   microphone and condition dropdowns then list only that area's devices.
   **Show all rooms** under a dropdown lists every area, for a device
   assigned somewhere else (e.g. a hall motion sensor). A new room takes
   the area's name; a room saved earlier keeps its name, so its sensors
   keep their entity IDs.
2. Pick how to listen: **Camera** (dropdown of your cameras),
   **Microphone** (dropdown of ESPHome microphones set up for Cough
   Tracker, see [Rooms without a camera](#rooms-without-a-camera-esphome-microphone))
   or **RTSP** (paste the camera's RTSP address; it is saved hidden).
3. Under **Start listening when**, add conditions: pick the device from the
   dropdown (type in the filter box to narrow a long list), pick **is** or
   **is not**, and pick the state.
4. Optional: **Once started, keep listening while**, e.g. the door is
   closed. A child who sleeps past the sound machine is still heard until
   the door opens.
5. Each condition shows the device's state now, and the room says whether
   it would be listening right now.
6. **Save and restart**. Saving waits until every room has its room
   chosen. The app restarts with the new rooms (about 15 s).

![Setup page, light](screenshots/setup-390-light.png)

The **Configuration** tab still works and shows the same values; the page
just writes them for you.

## Set up a room in the Configuration tab

**Configuration** tab, `rooms` (YAML). One entry per room:

```yaml
- name: Nursery
  area: nursery
  enabled: true
  camera_entity: camera.nursery_high_resolution_channel
  gate: >-
    binary_sensor.nursery_door=off,
    cover.nursery_shade=closed,
    media_player.nursery_sound_machine=playing
  keep_listening: binary_sensor.nursery_door=off
```

- **name**: shown on the device (`Cough Tracker Nursery`) and used in
  entity IDs (`sensor.cough_tracker_nursery_coughs`). Don't rename a room
  you want to keep history for: a new name is a new room.
- **area** (optional here, required on the setup page): the Home
  Assistant area ID (**Settings → Areas**, the end of the area's address).
  At each start the app puts the room's Cough Tracker device in that area,
  so its sensors show up in that room. Changing it never renames anything.
- **enabled**: `false` keeps the room's settings but never listens (e.g.
  until that child is sick). Its entities go unavailable.
- **gate**: conditions separated by commas (or new lines, or `and`), each
  `entity_id=state` or `entity_id!=state`, using the state as Home
  Assistant shows it in **Developer tools → States** (`off`, not `Closed`).
  All must hold. Unknown or unavailable never counts as holding.
- **keep_listening** (optional): conditions in the same form. Every gate
  condition is still needed to **start** a night or nap; once it has
  started, listening carries on while these hold, even if the gate stops
  holding. With `binary_sensor.nursery_door=off`, a child who sleeps past
  the sound machine is still heard until the door opens. Leave it out to
  need the whole gate the whole time.
- **camera_entity** or **stream_url**, see below, or **microphone**: the
  `switch.…_cough_tracker_stream` of an ESPHome microphone (see
  [Rooms without a camera](#rooms-without-a-camera-esphome-microphone)).
- **cough_threshold** (optional): overrides the app-wide threshold.

Add a second room the same way; both share one sound model.

## Audio source: RTSP URL (lightest) or camera entity

- **stream_url** (recommended): the camera's RTSP(S) address. The app asks
  the camera for **audio only**, so no video crosses the network and Home
  Assistant isn't involved. For UniFi Protect: **Protect → the camera →
  Settings → Advanced → RTSP**, turn on **Low**, and copy that address
  (it starts with `rtsps://` and ends with `?enableSrtp`). It contains an
  access token, so the field is a password field and the token is never
  logged.
- **camera_entity**: no address to copy; the app asks Home Assistant for
  the camera's stream. This keeps Home Assistant's stream running while the
  room is heard and downloads the video too (discarded, not decoded).

## Rooms without a camera: ESPHome microphone

Two devices work, both set up once in **ESPHome Builder** (the ESPHome
app in Home Assistant). Files are in
[`esphome/cough-mic/`](../esphome/cough-mic/README.md).

| Device | What it is | Notes |
|---|---|---|
| M5Stack ATOM Echo | A thumb-sized microphone and speaker on USB-C | Microphone only for Cough Tracker. Cheapest. |
| Home Assistant Voice (Preview Edition) | The voice assistant | Keeps working as a voice assistant too. Its audio chip cleans sound for speech, which may soften coughs: check with a few test coughs. |

1. In ESPHome Builder, add the device: for the ATOM Echo, **New device**,
   then paste [`atom-echo.example.yaml`](../esphome/cough-mic/atom-echo.example.yaml)
   below the generated API key; for the Voice, **Take control**, then add
   the `cough_mic` package from [`voice-pe.example.yaml`](../esphome/cough-mic/voice-pe.example.yaml).
   Set `cough_tracker_host` to Home Assistant's IP address
   (**Settings → System → Network**).
2. Install it. Home Assistant finds the device; add it.
3. On the setup page, pick **Microphone** for the room and choose the
   device from the dropdown. Add the room's conditions as usual.

How it stays private: the device sends nothing until Cough Tracker turns
its **Cough Tracker stream** switch on, which it does only while the
room's conditions hold, and turns it off again when they stop. The sound
goes straight to the app on your Home Assistant host (UDP port 41200) as
raw audio, is scored and discarded like a camera's. Nothing is recorded on
the device or the host. The app ignores sound from any other address.

## Nights, naps and pauses

- A **session** starts when the gate opens. If the gate closes (door opened
  to check in) and the room's **keep_listening** conditions (if any) don't
  hold, listening stops at once; if it re-opens within
  **pause_grace_minutes** (10), the same session continues. Otherwise the
  session ends, at the moment listening stopped.
- If Home Assistant doesn't answer when the app checks the conditions, the
  last answer is used for up to a minute, so a slow moment doesn't pause
  the room. After a minute with no answer, the room stops listening.
- Sessions that start between **night_starts** and **night_ends**
  (16:00–04:00) are nights, filed under the evening's date; others are naps.
- **Coughing episode**: coughs less than **episode_gap_seconds** (30) apart.
- **Longest quiet stretch**: longest listened time with no counted cough;
  a pause ends a stretch.

## Tuning

The **Peak cough score last minute** diagnostic sensor shows the highest
cough score the model gave in the last minute. Cough near the camera with
the sound machine on and watch it: if real coughs peak below the threshold,
lower `cough_threshold` (0.2); if TV, laughing or talking peaks above it,
raise it. The **Coughs this session** sensor's `possible_coughs` attribute
counts near misses (scores 0.15 up to the threshold).

What the model hears well: a cough within a few metres of the camera. What
it misses: quiet coughs under a loud sound machine, muffled coughs under
covers. Expect under-counting; compare nights with each other.

## Entities (per room)

`binary_sensor.cough_tracker_<room>_listening`, and sensors
`cough_tracker_<room>_status`, `_coughs`, `_coughs_last_hour`, `_episodes`,
`_longest_quiet`, `_last_cough`, `_peak_score`, `_last_night_coughs`,
`_last_night_coughs_per_hour`, `_last_night_episodes`,
`_last_night_longest_quiet`, `_last_nap_coughs`.

`last_night_coughs` attributes: `date`, `start`, `end`, `coughs`,
`episodes`, `coughs_per_hour`, `listening_minutes`,
`longest_quiet_minutes`, `possible_coughs`, `last_cough`, `hourly`
(`[["19:00", 3], ...]`) and `recent` (last 14 nights).

## Switching a room off

Each room has a **Cough detection** switch
(`switch.cough_tracker_<room>_detection`). Off never listens, whatever the
room's conditions; switching it off mid-session ends that night or nap at
once (so its summary goes out). It stays off across restarts and updates
until you switch it on. Put it on the room's dashboard page for a one-tap
toggle (the example card below has it at the top).

The switch shows the app's own state, so it flips back if the app didn't
take the command. Each tap is logged (`Room: detection switch set OFF`).
Turning a room off takes at most about 10 seconds even when the camera
stream is stuck: the app stops waiting for it, and the stuck stream ends
itself without counting anything more.

## Morning summary and dashboard

- [`blueprints/morning-summary.yaml`](blueprints/morning-summary.yaml):
  sends one notification when a night ends. To send the same report to
  other phones automatically, fill in **Group notify actions**, for example
  `notify.mobile_app_phone_a, notify.mobile_app_phone_b` (or one notify
  group). Leave it empty to keep it to yourself. After **Quiet nights**
  (3) nights in a row at or under **Quiet night rate** (1 cough an hour),
  you alone also get a suggestion to switch the room's cough detection
  off; set Quiet nights to 0 to never be asked.
- [`dashboards/cough-tracker-card.yaml`](dashboards/cough-tracker-card.yaml):
  tonight's numbers, a table of the last 14 nights, coughs per night and per hour.
- [`dashboards/cough-graph-card.js`](dashboards/cough-graph-card.js): a live
  chart of coughs per 10 minutes, time across the bottom from the start of
  the session to now, paused time shaded. To install it:
  1. Copy the file to `/config/www/cough-graph-card.js`.
  2. Settings → Dashboards → ⋮ → Resources → Add resource:
     `/local/cough-graph-card.js?v=0.1.1`, type JavaScript module.
  3. Add a manual card:

     ```yaml
     type: custom:cough-graph-card
     entity: sensor.cough_tracker_<room>_coughs
     visibility:
       - condition: state
         entity: sensor.cough_tracker_<room>_status
         state_not: idle
     ```

  The `visibility` block shows the chart only while a session is running
  or paused. Screenshots: [light](dashboards/screenshots/cough-graph-390-light.png),
  [dark](dashboards/screenshots/cough-graph-390-dark.png).

## Load on the host

One model (4 MB) shared by every room, one CPU thread, about two scores a
second per listening room. On a desktop CPU the whole pipeline (ffmpeg +
model) used about 0.5 % of one core and 60 MB of memory; expect a few
percent of one core on an ARM board such as an ODROID-N2. Nothing runs
while no room's gate is open.
