# ha-apps

Home Assistant apps by thermitehash.

[![Open your Home Assistant instance and show the add app repository dialog with this repository URL pre-filled.](https://my.home-assistant.io/badges/supervisor_add_addon_repository.svg)](https://my.home-assistant.io/redirect/supervisor_add_addon_repository/?repository_url=https%3A%2F%2Fgithub.com%2Fthermitehash%2Fha-apps)

## Apps

| App | What it does |
|---|---|
| [Pantry Hub](pantry-hub/) | RFID pantry inventory: Chainway UR4 reads become Grocy stock, with a barcode + RFID linking station. |
| [Phone Pairing](phone-pairing/) | One page to name phones, watches and iPads captured by the IRK pairing station, mark which kind each is (phone, work phone, watch, iPad), and link them to people (one phone and one watch each) or to nobody. |
| [Cough Tracker](cough-tracker/) | Counts coughs from a camera's microphone, per room, only while that room's conditions hold (door closed, sound machine on…). On-device sound model; counts only, no audio or video recorded. A trend tool, not medical. |
| [Fire Pages](fire-pages/) | For volunteer firefighters: turns page recordings (FireTextResponse) into call details with a map link, alerts by your rules, risk to home, and a history with a heat map. A convenience, never a replacement for the official alert. |

## ESPHome devices

| Device | What it does |
|---|---|
| [Linking station](esphome/linking-station/) | Kroger wall scanner + RFID linking for Pantry Hub. |
| [BLE room presence](esphome/ble-presence/) | M5Stack ATOM Lite / AtomS3 Lite Bluetooth proxies for Bermuda, plus an iPhone identity-key capture helper. |
| [Mini Scales](esphome/mini-scales/) | M5Stack Mini Scales (U177) weight sensor package for an ATOM's Grove port. |
| [Noise meter](esphome/noise-meter/) | M5Stack ATOM Echo "too loud" light: green / yellow / red LED from the built-in microphone, levels in Home Assistant. |
| [Touch clock](esphome/touch-clock/) | The time as raised braille on three servo-turned wheels, readable by fingertip in the dark, with printed numerals for daytime. AtomS3 Lite, 3D-printed case, no soldering. |

## Dashboards

| Card | What it does |
|---|---|
| [Floor plan](dashboards/floor-plan/) | Simplified plan of each floor with a marker where each Bermuda-tracked device is right now. |

## Automations

| Automation | What it does |
|---|---|
| [Vestaboard family location](automations/vestaboard-family-location/) | Brief Vestaboard Note takeover when a family member leaves home, reaches a named zone, or gets home, with debounce, cooldown and quiet hours. |

## What it does

Pantry Hub keeps your Grocy stock in step with what's actually in the pantry.

- A Chainway UR4 RFID reader reads the tagged items in the pantry when the
  door opens (or every hour). Items that arrive are added to Grocy; items
  that leave are consumed, the exact unit.
- A barcode + RFID **linking station** (the Kroger Restock wall scanner with
  an RFID unit added) links tags to Grocy products: scan the barcode, tap
  the tag.
- **Unload** groceries bought anywhere and **Stock-take** what's already on
  the shelves, from the station or a phone camera.
- Products you don't tag (salt, spices…) can be set to **No tags**: change
  their stock with − / + / Used up, a phone "Use" scan, Unload or Stock-take.
- With the separate Kroger Restock integration: product pictures, and
  Kroger deliveries listed as "Just bought" ready to tag.
- Home Assistant entities for reader status, tag counts, the Grocy queue and
  item events; a web UI in the Home Assistant sidebar.

Full documentation: the app's **Documentation** tab, or
[`pantry-hub/DOCS.md`](pantry-hub/DOCS.md).

## Requirements

- **Home Assistant OS** (or Supervised) with **Core 2026.11** or later
  (tested on Core 2026.11.2, OS 18.4, Supervisor 2026.11.0).
- The **Mosquitto broker** app and the MQTT integration.
- The **Grocy** app (or another Grocy server Home Assistant can reach), with
  a Pantry location and an API key.
- A **Chainway UR4** UHF RFID reader with antennas (four SP11s in the
  reference setup) and UHF tags on your items.
- Optional:
  - a **door contact sensor** on the pantry door (reads only when the door
    opens; without one, Pantry Hub checks every hour);
  - the **linking station**: the Kroger Restock wall scanner (M5Stack
    AtomS3 + QRCode2 base) with an M5Stack U107 UHF RFID unit, flashed
    with [`esphome/linking-station/`](esphome/linking-station/);
  - **Kroger Restock** for product pictures and "Just bought".

Images are prebuilt for `aarch64` and `amd64` and pulled from GHCR
(`ghcr.io/thermitehash/pantry-hub`), so nothing is compiled on your Home
Assistant host.

## Install

Use the button above, or add the repository by hand: **Settings → Apps →
App store → ⋮ → Repositories** and paste
`https://github.com/thermitehash/ha-apps`. Then open **Pantry Hub** in the
app store and select **Install**.

## iPhone app

A Pantry Hub iPhone app is coming. Its install link (a TestFlight public
beta first, then the App Store) will be posted here.

<!-- TestFlight / App Store link goes here when available. -->

It will talk only to your own Home Assistant; see [Privacy](#privacy).

## Setup

The step-by-step guide is [`docs/setup.md`](docs/setup.md); in short:

1. **Reader on the IoT VLAN with a static IP.** Put the UR4 on its own IoT
   network (the reference setup uses VLAN 99, `192.168.99.0/24`, reader at
   `192.168.99.202`) and use that IP as `reader_host`. The reader's
   discovery broadcasts don't cross VLANs, and none are needed.
2. **Firewall rule: Home Assistant → reader, TCP 8888.** Door-driven reading
   (the default) only needs Home Assistant to reach the reader on TCP 8888,
   with return traffic. No rule from the reader back to Home Assistant is
   needed (that's only for the `continuous` test mode, UDP 8888).
3. **Grocy API key in the app UI.** Enter the Grocy URL, API key and Pantry
   location ID in the app's **Configuration** tab in Home Assistant. Never
   put the API key in a file in a repository, a YAML you share, or an issue.
4. **Door sensor.** Pick it on the web UI's Settings page and use **Check
   it** to confirm open/closed.
5. **Linking station** (optional): flash
   [`esphome/linking-station/`](esphome/linking-station/), then follow
   [`docs/tagging.md`](docs/tagging.md).

## Compatibility

The linking station firmware and Pantry Hub talk over MQTT. Newer app
versions keep working with older firmware; you only need the firmware listed
to use the features added in that app version.

| Pantry Hub app | Linking station firmware | Needed for |
|---|---|---|
| 0.1.0 – 0.2.x | 0.1.0 | linking (scan barcode, tap tag) |
| 0.3.0 – 0.4.0 | 0.2.0 | the printed "already in stock" mode card |
| 0.4.1 – 0.4.2 | 0.3.0 | "Tag them" (counted link sessions) |
| 0.4.3 – 0.4.4 | 0.4.0 | Unload (triple-click) and Stock-take (hold 6 s) on the station |
| 0.4.5 – 0.4.6 | 0.4.1 | the "Tag tap pause" setting; RFID power step-up if 15 dBm is refused |
| 0.4.7 | 0.5.0 | Settings → Scanner buttons (choose what each gesture does), printed instructions with the current buttons |

Pantry Hub uses the [`aiochainway`](https://github.com/thermitehash/aiochainway)
library (v0.4.0) for the reader. Product pictures and "Just bought" need
Kroger Restock 0.17.2 or later; the "items from your Kroger order to
unload" prompt needs 0.17.3 or later.

## Privacy

We collect nothing: no accounts, analytics, tracking, ads or crash
reporting. Your data stays on your Home Assistant, your RFID reader and your
Grocy. Read the full [privacy policy](PRIVACY.md), which also covers the
planned iPhone app.

## Support

- Questions, bugs and ideas: [GitHub Issues](https://github.com/thermitehash/ha-apps/issues).
  Include the app version and the relevant part of the app's log (Settings →
  Apps → Pantry Hub → Log). Never post API keys or tokens.
- Before reporting, check the **Troubleshooting** section of
  [`pantry-hub/DOCS.md`](pantry-hub/DOCS.md) and the health line at the top
  of the Pantry page (tap it for Details).

## Uninstall

1. **Settings → Apps → Pantry Hub → Uninstall.** The app's database (tags,
   links, presence, its queue) is deleted with it.
2. Optionally remove the device: **Settings → Devices & services → MQTT →
   Pantry Hub → Delete**, so its entities don't linger as unavailable.
3. What stays, on purpose: your **Grocy** data (products, stock, and the
   pictures Pantry Hub saved as `pantryhub_<id>.jpg`), and the linking
   station, which keeps working as the Kroger Restock wall scanner.
4. To remove the repository too: **Settings → Apps → App store → ⋮ →
   Repositories**, remove `https://github.com/thermitehash/ha-apps`.

## Also in this repo

- [`esphome/linking-station/`](esphome/linking-station/): ESPHome firmware
  for the barcode + RFID linking station (the Kroger Restock wall scanner
  with an M5Stack UHF RFID unit added).
- [`docs/`](docs/): [setup](docs/setup.md), [automations](docs/automations.md),
  [tagging](docs/tagging.md).

## Development (macOS or Linux)

```sh
cd pantry-hub
python3.14 -m venv .venv && . .venv/bin/activate
pip install -e ".[dev]"
ruff format --check . && ruff check . && mypy
pytest --cov=pantry_hub --cov-branch
```

Run the hub locally against a real or fake Grocy and any MQTT broker:

```sh
PANTRY_HUB_OPTIONS=./options.json PANTRY_HUB_DATA=./data \
PANTRY_HUB_MQTT_HOST=localhost PANTRY_HUB_WEB_ALLOW='*' \
PANTRY_HUB_WEB_PORT=8099 python -m pantry_hub
```

The tests use `aiochainway.testing` (fake UR4), a fake Grocy server and an
in-process MQTT broker (`amqtt`). No hardware is needed.

CI runs the tests on Ubuntu (GitHub-hosted) and on macOS on a self-hosted
runner (label `woodbine-mac`). The macOS jobs skip pull requests from forks,
and fork PRs need approval before any workflow runs; see
[DECISIONS.md](DECISIONS.md).

## Conventions

SemVer; the app version lives only in `pantry-hub/config.yaml`. Every PR
that touches `pantry-hub/` bumps it and adds a `pantry-hub/CHANGELOG.md`
entry (CI checks). Branch `claude/…` → PR titled `vX.Y.Z: summary` →
squash-merge. Pushing a `pantry-hub-vX.Y.Z` tag (or merging a version bump to
`main`) publishes the images.

## License

MIT; see [LICENSE](LICENSE). Bundled third-party code is listed in
[`pantry-hub/THIRD_PARTY_NOTICES.md`](pantry-hub/THIRD_PARTY_NOTICES.md).
