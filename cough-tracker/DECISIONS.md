# Cough Tracker: decisions made without asking

## 0.1.0

1. **YAMNet on LiteRT in a small app, not Frigate.** Frigate's audio
   detection uses the same model but brings video detection, recording and
   far more memory. This app runs one 4 MB model on one CPU thread for all
   rooms: about 1–2 ms per second of audio on a desktop CPU, so a few
   percent of one core on an ARM board.
2. **Debian base image, not Alpine.** LiteRT (TensorFlow Lite) ships
   manylinux wheels only, so the image uses Home Assistant's Debian base and
   Debian's Python 3.13.
3. **Audio only, never stored.** RTSP asks the camera for the audio track
   only. Audio exists only in memory, one second at a time; only cough
   timestamps and counts are saved. No clips, even for tuning: the
   "Peak cough score last minute" sensor is the tuning aid instead.
4. **The gate fails closed.** A gate entity that is unknown, unavailable or
   missing counts as "not met", and so does a failed read. The room is never
   heard unless every condition is positively true.
5. **A brief gate break pauses, not ends.** Opening the door to check in
   stops listening at once, but the night continues if the gate re-opens
   within the grace period (10 min). Pauses break the "longest quiet
   stretch" (we didn't listen, so we can't call it quiet).
6. **Night vs nap by start time** (16:00–04:00 is a night). A night is
   filed under the evening's date.
7. **Default threshold 0.25.** Tested with real cough recordings mixed
   with brown noise (a sound machine) and AAC-encoded like a camera: 0.35
   missed most coughs under the noise; 0.25 caught two of three clips and
   counted nothing in 10 minutes of noise alone. Tune per room.
8. **Back-to-back coughs are under-counted.** A cough is counted when the
   score rises past the threshold and again every 1.5 s while it stays
   there. Trend over exact counts.
9. **Gate syntax is one text field** (`entity=state, entity!=state`)
   because the app options UI edits lists of rooms more easily than nested
   lists.
10. **MQTT device per room** (`Cough Tracker <room>`), so each room's
    entities group together and a second room can be added later without
    touching the first.
11. **Live chart is a small custom card** (0.1.1), not ApexCharts or a
    history graph: the built-in graphs plot a sensor's value over time,
    not counts per interval, and a HACS card would be one more thing to
    keep updated. The app publishes the 10-minute counts as attributes,
    so the card draws exactly what the app counted.
12. **10-minute bars, aligned to the clock.** Hourly bars hid short
    coughing fits; 5-minute bars were too thin on a phone over a
    12-hour night. The x-axis spans at least one hour so the first bar
    of a session is not the full card width.
13. **Gaps of 30 s or more are shaded as paused**; shorter gate blips
    would be invisible at this scale.
14. **Group report is sent automatically** (0.1.2; Heather: no button).
    Sharing is optional by setup: fill in *Group notify actions* or leave
    it empty. Nothing to tap in the morning.
15. **Group = a list of notify actions, not a notify group only.** Notify
    groups are YAML-only in Home Assistant; a comma-separated list works
    with Companion app phones directly, and a notify group still fits as
    one entry. Entries that aren't `notify.*` are dropped.
16. **The group gets exactly the text you got**, so a shared report never
    carries more than the counts already on your phone. One phone failing
    doesn't stop the others (`continue_on_error`).
17. **Keep listening until the door opens** (0.1.3, Heather: sick kids sleep
    past the sound machine). A separate per-room `keep_listening` option,
    not a change to the gate: starting still needs every gate condition
    (Heather: the sound machine is required to start). Once started, only
    the keep-listening conditions are checked, so the shade opening or the
    sound machine stopping doesn't end it; the door does. The door alone
    because an open door is the one sign the child is up or a parent is in
    the room; a shade can be opened on a timer while she sleeps. Ending
    still waits the pause grace, so a quick check-in with the door closed
    again carries on the same session.
18. **On/off is an MQTT switch the app owns**, not an app option or an
    input_boolean: it appears on the room's device with no extra setup,
    works for every room, and needs no app restart. Its state is saved
    with the room's sessions. Off ends the running session at once
    (rather than after the pause grace) because "off" should mean the
    microphone stops now; that night's summary still goes out.
19. **"Barely any coughs" = at or under 1 cough per hour for 3 nights in a
    row**, both inputs. Per hour, not per night, so a short night doesn't
    look quiet. The suggestion goes to you only, never the group, and is
    a suggestion: nothing switches off by itself (a child can relapse,
    and an automatic off would miss it).
20. **Setup page saves to the app's own options** (0.1.4) through the
    Supervisor, rather than keeping its own config file, so the
    Configuration tab, the page and start-up validation always agree.
    Needs `hassio_api: true` (default role allows `/addons/self/*`).
21. **No typed entity IDs on the page** (Heather): cameras, gate devices
    and states are dropdowns; a filter box narrows long lists on a phone.
    An entity saved earlier that no longer exists shows as "(not found)"
    rather than disappearing. The RTSP address stays a text field because
    it is an address, not an entity.
22. **Ingress only.** The page answers only the Supervisor's ingress proxy
    (172.30.32.2); no port is published. A saved stream URL is replaced by
    "saved (hidden)" and kept unless replaced or the room switches to a
    camera.
23. **Plain HTML, no build step.** One file served by the app; light and
    dark follow the device setting (ingress pages don't get HA themes).
24. **ESPHome microphones stream raw PCM over UDP** (0.1.4), using ESPHome's
    own `udp` component: no custom firmware code beyond a small lambda,
    nothing to compress or decode, and the app needs no ffmpeg for it.
    Same 16 kHz mono 16-bit format the model already takes.
25. **The app switches the device on and off** (a template switch,
    "Cough Tracker stream", restore ALWAYS_OFF), so sound only crosses the
    network while the room's conditions hold, the same rule as cameras.
26. **Devices are matched by address, not by name.** After the app turns a
    room's switch on, the first new sender is that room's device; rooms
    open one at a time so two can't swap. No names or keys to type: the
    setup page is one dropdown (Heather: keep setup easy). Other senders
    are dropped unread.
27. **Voice PE: no way to turn off the XMOS processing from ESPHome.** The
    package streams one processed channel (the wake word's, channel 1, gain
    4) and exposes the channel and gain as substitutions; the peak-score
    sensor shows whether coughs survive. The ATOM Echo's PDM microphone is
    unprocessed.
28. **ATOM Echos already ordered stay noise meters**; this only adds the
    option. A spare one, or the spare Voice, can be a cough microphone.
29. **A room is a Home Assistant area** (Heather: pick the room first, from
    HA's areas, and its cough sensors live there). Stored as `area` (the
    area ID). The page greys out the rest of the room until it is picked
    and won't save without it; the Configuration tab keeps it optional so
    older setups still start.
30. **The room's name is not the area's name for saved rooms.** The name
    makes the entity IDs, so a saved room keeps it (Adeline stays
    `sensor.cough_tracker_adeline_*`); only a new room takes the area's
    name.
31. **The app moves the device into the area at each start** through the
    device registry (`suggested_area` in discovery only applies when a
    device is first created). If someone moves it by hand, the next start
    puts it back: the setup page is the one place the room is set.
32. **Pickers list the room's devices first, "Show all rooms" for the
    rest** (Heather: filter by that area). A saved device from another
    area opens the list in "all" mode so nothing looks lost; an area with
    nothing of that kind lists every room.
33. **A slow Home Assistant doesn't pause a room** (0.1.5, Heather's OK):
    a failed read of the gate entities reuses the last good read for up to
    60 s, then fails closed as before. Trade-off: a door opened during a
    Home Assistant outage is noticed up to a minute late; the same delay
    already exists between 15-second polls.
34. **Stopping a room never waits on the audio task for more than 10 s**
    (0.1.6). Live, a stuck camera stream ignored being cancelled, so the
    gate check waited for it forever while holding the room's lock: the
    door opening was missed for hours and the on/off switch did nothing.
    Now the stop gives up waiting after 10 s, and every audio task carries
    a generation number: a task from before the stop quits at its next
    step and never scores or publishes again. MQTT commands run as their
    own tasks so a slow one can't block the connection's message loop.
    The exact place the cancel was lost wasn't found; this guards every
    path instead of one.
