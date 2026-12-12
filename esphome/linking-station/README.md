# Linking station firmware

This turns the Kroger Restock wall scanner into a barcode + RFID linking
station for [Pantry Hub](../../pantry-hub/). It's the same AtomS3 Lite +
QRCode2 base, plus an M5Stack Unit UHF-RFID (U107) on the Grove port. It
keeps the device name (`kroger-scanner`), the HA feedback action
(`esphome.kroger_scanner_feedback`) and everything Kroger mode does today,
so the existing Kroger feedback automation keeps working unchanged.

Config: [`kroger-scanner.yaml`](kroger-scanner.yaml) · U107 driver:
[`components/jrd4035/`](components/jrd4035/)

## Hardware

| Part | Notes |
|---|---|
| M5Stack **AtomS3 Lite** | RGB LED GPIO35, button GPIO41 |
| M5Stack **Atomic QRCode2 Base** (A133-B) | M14 scan engine, on the Atom's bottom header |
| M5Stack **Unit UHF-RFID** (U107) | JRD-4035 module, Grove cable to the Atom's Grove port |
| **5 V ≥ 2 A USB-C supply** | The QRCode2 base and the U107 together draw well over what the wall scanner's 1 A supply was sized for (the U107 alone can draw several hundred mA at full TX power). Use a 2 A or bigger supply and a short, good cable. |

**Housing:** the existing wall housing (`ha-kroger-restock`
`hardware/housing/`) doesn't fit the U107. Mount the U107 beside the scanner,
**antenna facing outward, away from where tagged items are stored**. Housing
changes will come in a separate `ha-kroger-restock` PR.

## Pins and UARTs

| Signal | AtomS3 pin | Notes |
|---|---|---|
| QRCode2 TX → Atom RX | GPIO5 | `scanner_rx_pin`, UART 115200 |
| Atom TX → QRCode2 RX | GPIO6 | `scanner_tx_pin` |
| QRCode2 TRIG | GPIO7 | pulse-trigger mode only; unused (auto mode) |
| QRCode2 LED | GPIO8 | illumination, driven by the M14; unused |
| U107 TX → Atom RX | GPIO1 (Grove) | `u107_rx_pin`, UART 115200 |
| Atom TX → U107 RX | GPIO2 (Grove) | `u107_tx_pin`. **If no tag is ever read, swap GPIO1/GPIO2.** |
| U107 power | Grove 5 V | from USB-C |
| RGB LED | GPIO35 | |
| Button | GPIO41 | active low |

The ESP32-S3 has three hardware UARTs: one goes to the scanner and one to
the U107. Logs go over USB-CDC (`hardware_uart: USB_SERIAL_JTAG`).

## Button (firmware 0.5.0)

Six gestures, each set to one of nine actions. Change them in Home
Assistant (the device's **Single press action** … **Long hold action**
selects and **Short hold time (s)** / **Long hold time (s)**, under
Configuration) or in Pantry Hub → **Settings → Scanner buttons**. The device
keeps the settings (they survive a reboot) and both places stay in sync.

| Gesture | How | Default action |
|---|---|---|
| Single press | press once | Status check |
| Double press | press twice quickly | Unload on/off |
| Triple press | press three times quickly | Link tags on/off |
| Quadruple press | press four times quickly | Print instructions |
| Short hold | hold until the LED turns **white** (default 2 s) | Print grocery list |
| Long hold | hold until the LED turns **amber** (default 5 s) | Stock-take on/off |

| Action | What it does | LED |
|---|---|---|
| Nothing | nothing | — |
| Status check | checks Wi-Fi, Home Assistant, MQTT and Kroger Restock's last answer to this device; details in the log and the **Status check** sensor | green all OK, red if not |
| Unload on/off | scan groceries bought elsewhere into Pantry Hub's Just bought; never the Kroger cart | slow green pulse |
| Link tags on/off | pair RFID tags with products; needs the U107 | dim blue pulse; **two red blinks** (stays in normal mode) if the RFID reader doesn't answer |
| Stock-take on/off | count what's in the pantry, then review in Pantry Hub | slow amber pulse |
| Print grocery list | `kroger_restock.print_list` (receipt) | white; red on error |
| Print instructions | Pantry Hub prints a how-to sheet with the **current** button settings | white |
| Sync Kroger cart now | `kroger_restock.sync` then `kroger_restock.check_stock` | white |
| Send event to HA | HA event `esphome.kroger_scanner_button` with `gesture` and `station` (ESPHome can only fire `esphome.*` events) | white |

Fixed, not configurable:

- A **single press** inside Unload, Link tags or Stock-take always leaves it
  (one cyan flash), whatever single press is set to.
- A hold released **before the short-hold time** does nothing.
- The long-hold time is always at least 1 s longer than the short-hold time
  (changing one moves the other).

Timing: a press up to 0.5 s is a tap; the next tap must start within
0.4 s. A single press therefore fires 0.4 s after you let go; the fourth tap
fires at once. A tap followed by a hold counts only the hold. Gesture
recognition is `link_mode::Buttons` in [`include/link_mode.h`](include/link_mode.h),
host-tested in `tests/test_buttons.cpp`.

MQTT (Pantry Hub's page uses these): the device publishes its settings,
retained, to `pantry_hub/linking/kroger_scanner/buttons`
(`{"single": "status", …, "short_hold_s": 2.0, "long_hold_s": 5.0, "rfid": true, "version": "0.5.0"}`)
and takes changes on `.../buttons/set` (any gesture key → action key, the
hold times, or `{"reset": true}`) and `.../buttons/run` (`{"gesture": "double"}`
runs that gesture's action once: the page's **Try it**). Last write wins.

## Motion sensing (firmware 0.5.1)

With `scan_mode: "0x05"` (motion sensing, what the Woodbine scanner uses)
the M14 watches its camera image and turns on its light and laser when the
scene changes enough. **Motion sensitivity** (a Configuration number on the
device in Home Assistant, 1 to 5) sets how much change that takes:

| Level | Behaviour |
|---|---|
| 1 | Needs the most motion: a product held up close. Fewest false wakes. |
| 2 | **Firmware default (0.5.1+).** One step less sensitive than the M14's own default. |
| 3 | The M14's factory default (what 0.5.0 and earlier used). |
| 4–5 | Wakes on small changes: people walking past, light changing. |

The firmware sends the level to the M14 (`21 61 44 LL`) at boot and
whenever the number changes, so it takes effect immediately with no
reflash, and the device remembers it across reboots. In auto mode
(`0x02`) the M14 ignores it. The first-boot value comes from the
`motion_sensitivity` substitution.

If real scans start getting missed at level 1, go back to 2.

## Modes

| | Kroger mode (default) | Link mode |
|---|---|---|
| Enter / leave | the default | **Link tags on/off** (default: triple press); leave with a single press, the same action again, or 60 s idle |
| LED when idle | off (unchanged) | slow, dim **blue pulse** |
| Barcode | `kroger_restock.scan_upc` with `source: esphome`, exactly as before | published to `pantry_hub/linking/kroger_scanner/barcode`; the U107 then polls for up to 15 s and publishes the strongest tag to `.../tag` |
| Result | HA feedback automation: green in cart, amber waiting, blue needs review, red error | hub result on `.../result`: **green** linked, **amber** unknown barcode, **magenta** tag already linked, **red** error/timeout |

Leaving a mode shows one short cyan flash, then the LED goes off.

### Unload and Stock-take (firmware 0.4.0+)

| | Unload | Stock-take |
|---|---|---|
| Enter | **Unload on/off** (default: double press), or Pantry Hub's **Start unloading** | **Stock-take on/off** (default: long hold), or Pantry Hub's **Start stock-take** |
| LED when idle | slow **green** pulse | slow **amber** pulse |
| Barcode | published to `pantry_hub/linking/kroger_scanner/scan` with `"mode": "unload"`; **never** `kroger_restock.scan_upc` | same, `"mode": "stocktake"` |
| Result | green: added / counted; amber: no product found; red: error | same |
| Leave | single press, the same action again, 3 min without a scan, or Pantry Hub | single press, the same action again, 3 min idle, or Pantry Hub |

Every mode change is published to `.../mode_state` (`kroger`, `link`,
`unload`, `stocktake`); Pantry Hub's web UI sends `.../mode`
(`unload`, `stocktake`, `off`). Tag N during a stock-take runs a counted
session and then returns to Stock-take. The mode logic is in
`include/link_mode.h` (`State`, host-tested).

### Counted session (Pantry Hub "Just bought")

Firmware 0.3.0+. When you tap **Tag them** on a Kroger delivery in Pantry
Hub, the hub publishes `pantry_hub/linking/kroger_scanner/start`
`{"barcode": "...", "count": 3}`. The station enters link mode (same dim
**blue** pulse) and starts the U107 without a barcode scan. Tap one tag at a
time: each result flashes as usual (green linked, magenta already linked and
skipped), then after the **Tag tap pause** (a setting on the device page,
1–4 s, default 1.5 s; firmware 0.4.1+) the station scans for the next tag. It stops when
the hub's result says `remaining: 0`, on a timeout or error (red), when you
scan a barcode (a normal link replaces it), or when link mode ends. The hub
ends the session 60 s after the last tag.

### In-stock session (mode card)

For tagging stock Grocy already counts. Print
[`docs/mode-card-in-stock.pdf`](../../docs/mode-card-in-stock.pdf) (or the
PNG) at 100%: a credit-card-sized card with the QR code
`PANTRY-HUB:IN-STOCK`.

1. Link tags (default: triple press): link mode (dim **blue** pulse).
2. Scan the card: the pulse turns dim **amber**. That's the in-stock session.
3. Link items as usual. Every link is published with `"in_stock": true`,
   so Pantry Hub skips the Grocy add for that item's current (or next)
   arrival. When it leaves the pantry, one unit is still consumed.
4. End the session by scanning the card again (back to blue), by
   a single press (leaves link mode), or by 60 s of inactivity.

The card does nothing in Kroger mode (amber double blink, like any other
QR code). The **In-stock session** binary sensor shows the state in Home
Assistant. Mode logic lives in [`include/link_mode.h`](include/link_mode.h)
and is unit-tested on the host.

### U107 radio

- TX power defaults to **15 dBm** (`u107_tx_power_dbm`), low so only the item
  in your hand is read. The U107 is specified up to 26 dBm. If the module
  rejects the value (some JRD-4035/M100 modules only accept ~18.5–26 dBm),
  firmware 0.4.1+ steps up 1 dBm at a time to the **lowest value it
  accepts** and logs it once ("TX power is 19.0 dBm: the lowest the module
  accepts"). Put that value in `u107_tx_power_dbm` to skip the steps.
- The radio transmits only during a link scan. Outside a scan the module is
  sent to sleep (`0x17`) and nothing polls it, so in normal Kroger use the
  wall scanner never reads tagged items nearby. The Grove port still
  supplies 5 V to the module; cutting that would need extra hardware.
- After the first tag it keeps polling for 1 s and sends only the strongest
  tag, which avoids linking a neighbouring item. The hub applies the same
  1 s rule.

### Beep (unverified, off by default)

The QRCode2's buzzer belongs to the M14 scan engine. Its documented UART
command only switches "beep on successful decode" (`21 63 42 01`), which
already confirms every barcode read. The **Link result beep (unverified)**
switch (a config entity, off by default) sends `m14_beep_cmd` 1/2/3 times
after a link result. With the default bytes this may make no sound. If you
find a direct buzzer command in M5Stack's M14 manual, put it in
`m14_beep_cmd`. The LED is the primary feedback either way.

## Install

1. Copy `kroger-scanner.yaml`, the `components/` folder and the `include/`
   folder into your ESPHome config folder (keep them side by side).
2. `secrets.yaml`: copy [`secrets.yaml.example`](secrets.yaml.example) and
   fill it in. **Keep the wall scanner's existing `kroger_scanner_api_key`**
   so Home Assistant stays paired. Add an MQTT user (a Home Assistant user,
   e.g. `linking-station`) for the Mosquitto broker.
3. Flash it (OTA from the ESPHome dashboard works, since it's the same
   device).
4. In Home Assistant, the ESPHome device must still have **Allow the device
   to perform Home Assistant actions** on.
5. Triple press the button (default **Link tags**): the LED should pulse
   blue. Scan a product, hold its tag near the U107, and watch for green.
   Press once to leave. Quadruple press prints the how-to sheet.

MQTT is used only for the linking topics. MQTT discovery is off, so the
device's entities come from the native API as before (**Link mode**,
**In-stock session**, **Last linked tag**, **Link result beep (unverified)**;
0.5.0: the six **… action** selects, **Short hold time (s)**, **Long hold
time (s)**, **Status check** and **RFID reader**; 0.5.1: **Motion
sensitivity**).

### Print instructions and the HA script

Firmware 0.5.0 asks **Pantry Hub** to print the sheet (MQTT
`pantry_hub/linking/kroger_scanner/print_instructions`, with the current
settings); Pantry Hub builds it and prints it with a Home Assistant action
(default `tiny_press.print_text`, changeable on the Scanner buttons page).
`script.print_kroger_scanner_instructions` keeps working as a wrapper:

```yaml
alias: Print Kroger Scanner instructions
mode: single
sequence:
  - action: mqtt.publish
    data:
      topic: pantry_hub/linking/kroger_scanner/print_instructions
      payload: ""
```

## Validate and test locally

```sh
pip install esphome
cp secrets.yaml.example secrets.yaml   # dummy values are fine for validation
esphome config kroger-scanner.yaml
g++ -std=c++17 -Wall -Wextra -Werror -Icomponents/jrd4035 tests/test_jrd4035_protocol.cpp -o /tmp/t && /tmp/t
g++ -std=c++17 -Wall -Wextra -Werror -Iinclude tests/test_link_mode.cpp -o /tmp/l && /tmp/l
g++ -std=c++17 -Wall -Wextra -Werror -Iinclude tests/test_buttons.cpp -o /tmp/b && /tmp/b
```

The protocol code (`jrd4035_protocol.h`) has no ESPHome dependencies and is
unit-tested on the host. The frame format and command bytes come from
M5Stack's published U107 / JRD-4035 command set. Nothing here has run on
real hardware yet.
