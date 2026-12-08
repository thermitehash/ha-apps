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
