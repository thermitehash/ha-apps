# Changelog

## 0.1.0

- First release. Counts coughs from a camera's microphone with the YAMNet
  sound model on the Home Assistant host, per room, only while that room's
  gate conditions all hold. No audio or video is recorded or stored: only
  cough times and counts.
- Per room: listening status, coughs this session, coughs in the last hour,
  coughing episodes, longest quiet stretch, last cough, plus last night's
  and last nap's totals (with the last 14 as attributes) for trends.
- Morning summary blueprint and a dashboard card.
