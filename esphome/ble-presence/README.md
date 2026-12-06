# BLE room presence (Bermuda)

Room-level presence for phones in Home Assistant: one M5Stack ATOM Lite
(Mouser 170-C008) or AtomS3 Lite (C124) per room runs as an ESPHome Bluetooth proxy, the
[Bermuda](https://github.com/agittins/bermuda) integration (Marketplace/HACS)
turns their signal readings into an area per device, and Home Assistant's
built-in **Private BLE Device** integration lets Bermuda follow iPhones,
whose Bluetooth address changes every few minutes.

No soldering: each ATOM Lite only needs a USB-C cable and a USB charger.

| File | What it is |
|---|---|
| `atom-lite-ble-proxy.yaml` | Shared room-proxy config, used as a remote package |
| `room-stub.example.yaml` | Per-room device config to paste into ESPHome Builder |
| `irk-capture-atom-lite.yaml` | One-off helper that captures an iPhone's identity key (IRK) |
| `secrets.yaml.example` | Secrets the files above expect |

## 1. Capture each iPhone's identity key (one ATOM Lite, once)

1. In ESPHome Builder: **New device** → skip the wizard → paste
   `irk-capture-atom-lite.yaml`. Add `irk_capture_api_key` and
   `ble_proxy_fallback_password` to secrets (Builder's **Secrets** button).
2. Plug the ATOM Lite into the computer and **Install → Plug into this
   computer** (the first flash must be over USB).
3. Adopt it in HA (Settings → Devices & services → ESPHome).
4. On the device page select the **Heart Sensor** profile. On the iPhone:
   Settings → Bluetooth → tap **IRK Capture** → Pair.
5. Copy the value of the **IRK** sensor. Repeat for each phone / Apple Watch
   (forget the earlier pairing first).
6. For each key: Settings → Devices & services → **Add integration →
   Private BLE Device** → paste the IRK. It finishes once a proxy has seen
   that phone, so do this after step 2 below if it reports "not found".

Treat IRKs like passwords: they let anything near the house recognise that
phone. Paste them only into the HA UI.

## 1b. Permanent pairing station (automatic adding)

Instead of copying keys by hand, the capture helper can stay plugged in as a
pairing station that guests and family pair with once:

1. In the helper's YAML, give it a friendly Bluetooth name (12 characters at
   most; the IRK capture component cuts longer ones) and keep it across
   restarts:

   ```yaml
   irk_capture:
     ble_name: "WoodbinePair"
   ```

2. ESPHome integration → helper → **Configure** → tick **Allow the device to
   perform Home Assistant actions** (the capture fires `esphome.irk_captured`).
3. A long-lived token in `secrets.yaml` as `ha_api_auth: "Bearer <token>"`, and
   two REST commands under `rest_command:` in `configuration.yaml` (Private BLE
   Device can only be added through its config flow):

   ```yaml
   rest_command:
     irk_flow_start:
       url: http://localhost:8123/api/config/config_entries/flow
       method: POST
       headers:
         Authorization: !secret ha_api_auth
       content_type: application/json
       payload: '{"handler": "private_ble_device"}'
     irk_flow_submit:
       url: "http://localhost:8123/api/config/config_entries/flow/{{ flow_id }}"
       method: POST
       headers:
         Authorization: !secret ha_api_auth
       content_type: application/json
       payload: '{"irk": "{{ irk }}"}'
   ```

4. Two automations (created in the HA UI):
   - **IRK Capture: auto-add captured phones to Private BLE Device** — on a
     verified capture: rotate the station's address and restore its name (so
     re-pairing phones still see it), start the flow, submit the key, retry
     up to 10 minutes while no proxy has heard the phone yet. Notifies on
     failure and on "already tracked". Never puts the key in a notification.
   - **IRK Capture: remind to name tracked phones** — a persistent
     notification per unnamed Private BLE device (linking to the
     [Phone Pairing](../../phone-pairing/) app), re-created after restarts, and
     one per person linked to more than one tracked device.

Name the device and pick who carries it in the **Phone Pairing** app.

## 2. Turn every ATOM Lite into a room proxy

For each ATOM Lite (including the helper once you are done with it):

1. ESPHome Builder → **New device** named `ble-proxy-<room>` → replace its YAML
   with `room-stub.example.yaml`, changing `name`, `friendly_name` and the
   API-key secret name. Keep the API key Builder generated.
2. Install over USB the first time, OTA after that.
3. Add it in HA (Settings → Devices & services → ESPHome → Add) and pick
   its **area** in that dialog. Bermuda uses the HA area of each proxy, so
   moving a proxy later only needs its area changed in HA.
4. The proxy appears under Settings → Bluetooth.

Place proxies in the rooms you most want to tell apart, roughly in the middle
of each, not all along one hallway. Avoid metal cabinets and the back of TVs.

## 3. Bermuda

Bermuda is installed from the Marketplace. Add it under Settings → Devices &
services → **Add integration → Bermuda BLE Trilateration**, then in its
**Configure** options select the Private BLE Devices to track. Each tracked
phone gets an **Area** sensor and per-proxy distance sensors.

Tuning: if a phone flips between neighbouring rooms, raise Bermuda's
smoothing samples or add a proxy in the room it should resolve to.

A room proxy can also host a Mini Scales unit on its Grove port: see
[`../mini-scales/`](../mini-scales/).

## Notes

- The ATOM Echo noise meters must **not** run `bluetooth_proxy`: ESPHome
  warns that audio and Bluetooth on the same chip are unstable.
- Remote package `refresh: 0s` means Builder fetches `main` on every
  install, the same as the linking station.
