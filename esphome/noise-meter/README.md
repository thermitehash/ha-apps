# Noise meter (ESPHome, M5Stack ATOM Echo)

A small "too loud" light for a room: the ATOM Echo's built-in microphone
measures the sound level twice a second and its LED shows it.

| LED | Meaning |
|---|---|
| Green | Calm (below **Getting loud at**) |
| Yellow | Getting loud |
| Red | Too loud (at or above **Too loud at**) |
| Blue | Microphone not running |

A colour change waits for two readings in a row (1 s), so a single clap
doesn't flash red. The button on top turns the light on or off by hand.

## Files

| File | Use |
|---|---|
| `atom-echo-noise-meter.yaml` | The package (pulled from GitHub by ESPHome Builder) |
| `noise-meter.example.yaml` | Stub to paste into ESPHome Builder, one per ATOM Echo |
| `secrets.yaml.example` | Secret names the package uses (for local checks) |

In ESPHome Builder, create a device for an ATOM Echo, paste the stub, change
the two names, and keep the API key Builder generated. The package also
needs `noise_meter_fallback_password` in Builder's secrets (the hotspot
password if Wi-Fi fails). Pick the room when you add the device in Home
Assistant; nothing in the YAML sets it.

## In Home Assistant

| Entity | What it is |
|---|---|
| Sound level | Average level, sent every 5 s |
| Sound peak | Loudest moment in the last 5 s |
| Noise | Calm / Getting loud / Too loud, as the LED shows it |
| Level light | Turns the LED on or off (for the night, say) |
| Getting loud at, Too loud at | The two limits, in dB |
| Light brightness | LED brightness |
| Calibration offset | Shifts every reading (see below) |

Use **Noise** in an automation to colour a bigger light in the room.

## Calibrate once

This is not a certified meter: the level is the microphone's RMS level
shifted to an approximate dB scale, without A-weighting. Hold a phone
sound-meter app next to the device in a steady sound (a fan, music), compare
with **Sound level**, and set **Calibration offset** to the difference.

Nothing is recorded or sent except the numbers. The speaker is unused.

## Hourly history card

`dashboard/noise-hourly-card.js` draws one bar per hour, the loudest
5-minute average of **Sound level** in that hour, for the last 14 days
(`days:` 1-60). The 5-minute average comes from a Statistics helper
(Settings > Devices & services > Helpers > Statistics): source
`sensor.<meter>_sound_level`, characteristic *Average (linear)*, max age
5 minutes, sampling size 200, entity id `sensor.<meter>_sound_level_5_min`.
The card reads the helper's hourly `max` from Home Assistant's long-term
statistics, which are kept indefinitely, so the window doesn't depend on the
recorder's purge setting. Hours before the helper existed are filled from
Sound level's 5-minute statistics while the recorder still has them
(10 days by default). Bars are green,
yellow or red by the meter's own **Getting loud at** / **Too loud at**
numbers, read live: change a limit and the history recolours. The chart
starts at the first hour on record and grows toward the full window; each
hour gets 8 to 28 px, so once the hours no longer fit (about two days on a
phone) it scrolls sideways, newest hour at the right. Tap a bar to read it.

```yaml
type: custom:noise-hourly-card
entity: sensor.noise_meter_playroom_sound_level_5_min
# or _sound_level for the loudest 5 s average, _sound_peak for the loudest
# split second (each reads higher: short bursts count in full)
# Optional: leave out hours before the meter reached its spot.
start: "2026-01-01T08:00:00-06:00"
# Optional: live dial of Sound level, bands at the same two limits.
gauge: true
```

With `gauge: true` the card adds a live dial of the 5 s **Sound level**
(`gauge_entity` to override; range `gauge_min` 30 to `gauge_max` 100 dB).
Its green, amber and red bands move with the limit numbers, like the bars.
On a phone the dial sits above the chart; once the card is wide enough for
both it sits beside it.

### TV marks

With `tv_entity` the card draws a band above the bars over every hour the
TV was on, and the tap readout adds how many minutes. `tv_entity` is a
template sensor helper (Settings > Devices & services > Helpers > Template >
Sensor) with state class *Measurement*, unit `%` and this state:

```
{{ 0 if states('media_player.great_room_tv') in ['off', 'standby', 'unavailable', 'unknown'] else 100 }}
```

Its hourly mean (the share of the hour the TV was on) goes into long-term
statistics, kept indefinitely. `tv_source` (the media player) fills the
hours before the helper existed from state history, while the recorder still
has it.

```yaml
tv_entity: sensor.great_room_tv_on
tv_source: media_player.great_room_tv
```

Add the file as a dashboard resource (JavaScript module). Smoke test at
390x844, light and dark: `cd dashboard/smoke && node run.js`.
