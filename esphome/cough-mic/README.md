# Cough Tracker microphones (ESPHome)

For a room with no camera, [Cough Tracker](../../cough-tracker/DOCS.md) can
listen through a small ESPHome microphone:

| File | Use |
|---|---|
| `atom-echo-cough-mic.yaml` | M5Stack ATOM Echo as a Cough Tracker microphone only |
| `atom-echo.example.yaml` | Stub to paste into ESPHome Builder for an ATOM Echo |
| `voice-pe-cough-mic.yaml` | Adds Cough Tracker to a Home Assistant Voice (it stays a voice assistant) |
| `voice-pe.example.yaml` | The Voice's ESPHome config with the Cough Tracker package added |

Each device gets a **Cough Tracker stream** switch. Cough Tracker turns it
on only while the room's conditions hold and off when they stop. While on,
the device sends raw 16 kHz mono 16-bit sound to UDP port 41200 on the
Home Assistant host (`cough_tracker_host`). Nothing is recorded.

Substitutions you can change: `cough_tracker_host` (required: Home
Assistant's IP), `cough_gain` (digital gain), and on the Voice
`cough_channel` (`1` = the wake word's channel, `0` = the other).

The Voice's audio chip (XMOS) cleans sound for speech before ESPHome sees
it, and ESPHome can't turn that off, so coughs may come through softer.
Check the app's **Peak cough score** sensor with a few test coughs.

CI validates both configs and compiles both firmwares (`tests/`).
