# Cough Tracker

Counts coughs heard by a camera's microphone, per room, with a small sound
model running on the Home Assistant host. It listens **only while every
condition you set for the room holds** (for example: door closed, shade
closed, sound machine playing), and it keeps **counts only: no audio or
video is recorded or stored**.

It's a trend tool for "how was last night?", not a medical device. Coughs
under a loud sound machine, or far from the camera, are missed; laughs and
sneezes can occasionally count.

## What you get (per room)

| Entity | Meaning |
|---|---|
| Cough detection | Switch: off never listens (e.g. once the child is better) |
| Listening | On while the room is being heard |
| Status | idle, listening, paused (gate broke briefly), stream_error |
| Coughs this session | Tonight's (or this nap's) count so far |
| Coughs last hour | Rolling 60 minutes |
| Coughing episodes this session | Coughs within 30 s of each other are one episode |
| Longest quiet stretch this session | Minutes with no cough while listening |
| Last cough | Time of the last counted cough |
| Last night coughs / per hour / episodes / longest quiet | The last finished night, kept as long-term statistics for trends; attributes hold the hourly breakdown and the last 14 nights |
| Last nap coughs | The last finished nap |
| Peak cough score last minute | Diagnostic, for tuning the threshold |

## Install

1. Add this repository to the app store (button in the
   [repository README](../README.md)), install **Cough Tracker**.
2. The **Mosquitto broker** app and the MQTT integration must be set up.
3. Start the app, open **Cough Tracker** in the sidebar and add a room
   with the dropdowns (see [DOCS.md](DOCS.md)).

Optional: the [morning summary blueprint](blueprints/morning-summary.yaml),
the [dashboard card](dashboards/cough-tracker-card.yaml) and the live [cough graph card](dashboards/cough-graph-card.js) (coughs per 10 minutes, see DOCS).

## Privacy

Audio is decoded in memory one second at a time, scored, and discarded.
Nothing leaves the Home Assistant host. The app stores only cough
timestamps and per-session summaries in its own data folder, for
`keep_days` (90 by default). See [PRIVACY.md](PRIVACY.md).

## Credits

YAMNet sound classifier © Google, Apache License 2.0
([model card](https://www.kaggle.com/models/google/yamnet)), downloaded at
build time and pinned by checksum.
