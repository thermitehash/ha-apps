# Privacy policy: Cough Tracker

**Effective date: 8 December 2026**

This policy covers **Cough Tracker**, the Home Assistant app in
`cough-tracker/`. "We" means the developer, thermitehash.

## The short version

**We collect nothing, and the app records nothing.** No audio or video is
recorded, saved or sent anywhere. There are no accounts, analytics or
crash reports, and no servers of ours.

## What the app does with audio

- It listens to a room only while every condition you configured for that
  room is true (for example: door closed, shade closed, sound machine on).
  If any condition is false or unknown, it doesn't open the stream.
- It asks the camera for the **audio track only**. The audio is decoded
  into memory one second at a time, scored by a sound model running on your
  Home Assistant host, and discarded at once.
- With an ESPHome microphone instead of a camera, the device sends sound
  only while the app has switched it on (only while the room's conditions
  hold), straight to the app on your Home Assistant host over your local
  network. It is handled the same way: scored in memory and discarded.
- Video is never requested over RTSP. If you use a camera entity instead of
  an RTSP URL, Home Assistant's own stream includes video, which the app
  discards without decoding.

## What the app stores

In its data folder on your Home Assistant host, per room:

- the times of counted coughs in the current session, and
- a summary of each finished night or nap (counts, episodes, minutes
  listened, longest quiet stretch, coughs per hour, an hourly breakdown).

Summaries older than `keep_days` (90 by default) are deleted. The same
numbers are published to your MQTT broker so Home Assistant can show and
chart them; Home Assistant's recorder keeps them under your own settings.

## Third parties

None at run time. The sound model (YAMNet, © Google, Apache 2.0) is
downloaded once, when the app image is built, from Google's model storage.

## Contact

Open an issue at https://github.com/thermitehash/ha-apps/issues.

The setup page (0.1.3) is reachable only through Home Assistant's sidebar
(ingress). It reads entity names and states to fill its dropdowns and never
shows a saved RTSP address.
