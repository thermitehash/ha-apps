# Fire Pages

For volunteer firefighters whose department pages through **FireTextResponse**:
turns the page recording into readable call details in Home Assistant.

> **A convenience, never the alert itself.** Transcripts are made by a machine
> from noisy radio audio and can be wrong. Always respond to your official
> alert.

| Calls | History | Alerts |
|---|---|---|
| ![A call's details, light](../docs/screenshots/fire-pages-390-calls-light.png) | ![Heat map and calls by month, light](../docs/screenshots/fire-pages-390-history-light.png) | ![Alert rules, dark](../docs/screenshots/fire-pages-390-alerts-dark.png) |

(Made-up calls. The map is blank because the test runs offline.)

- **From notification to details**: share the alert, paste it, or choose a
  screenshot. You get date, time, address, nature and other details,
  with doubtful parts listed under **Check**.
- **Alerts by your rules**: critical (sounds on silent), time-sensitive,
  normal, quiet or none, by kind of call, risk to home, distance or a word.
  Tapping the alert opens **Google Maps**.
- **Risk to home**: from the kind of call and its distance. An unclear address
  is always **unknown**, never "no risk".
- **Misheard road names** are matched by sound to real roads near your home.
  You see both what was heard and what it became.
- **History**: heat map, and calls by time of day, day of the week and month,
  for all calls or one type.
- **Dashboard card**: the latest call with its map and a timer, and a sensor to
  show it only while a call is recent.
- **Listen again** for 7 days, or as long as you choose, and **correct** anything; the map, trends and
  risk use your corrections.

Full documentation: the app's **Documentation** tab, or [`DOCS.md`](DOCS.md).

## Install

Add this repository to the app store (Settings → Apps → App store → ⋮ →
Repositories → `https://github.com/thermitehash/ha-apps`), install **Fire
Pages**, fill in its Configuration tab, start it, and turn on **Show in
sidebar**. The image is built on the device (no prebuilt image).

## Privacy

Calls can include addresses and medical information. They stay on your Home
Assistant, apart from what the services you choose need. See
[`PRIVACY.md`](../PRIVACY.md#fire-pages).
