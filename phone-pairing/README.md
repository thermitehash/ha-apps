# Phone Pairing

One page in the Home Assistant sidebar to name the phones and iPads captured
by the IRK pairing station (**WoodbinePair**, see
[`esphome/ble-presence/`](../esphome/ble-presence/)) and link each one to a
person, or to nobody.

![Phone Pairing at 390×844, light](../docs/screenshots/phone-pairing-390-light.png)

- **New** lists devices just added to Private BLE Device, newest first, with
  the time they were paired (one phone pairs at a time, so the time tells
  them apart). Type a name, pick the person who always carries it, **Save**:
  the device is renamed and linked in one step.
- **Nobody (work phone, iPad, shared)** keeps a device tracked (its room
  still shows) without linking it to a person, so a device left at home never
  marks anyone home.
- **Tracked** lists named devices with who carries them; **Edit** changes
  either, **Remove** stops tracking a replaced phone (unlinks it and deletes
  its Private BLE Device entry; pairing again brings it back).
- A person linked to more than one tracked device gets a warning on the page.
- **Pairing station** card: status, Bluetooth name, start/stop advertising
  and a new address, without opening ESPHome.
- **Adds captured phones automatically**: when the station captures a phone,
  the app adds it to Private BLE Device and gives the station a new address
  for the next one. No token or YAML needed.

Full documentation: the app's **Documentation** tab, or [`DOCS.md`](DOCS.md).

## Install

Add this repository to the app store (Settings → Apps → App store → ⋮ →
Repositories → `https://github.com/thermitehash/ha-apps`), install **Phone
Pairing**, start it, and turn on **Show in sidebar**. The image is small and is
built on the device (no prebuilt image).

## Privacy

The app talks only to your own Home Assistant, through the Supervisor. It
reads the device and entity registries, people and states, and writes only
the device name, people's tracked devices, adds captured phones to Private
BLE Device, presses the station's refresh button and (on **Remove**) deletes a
Private BLE Device entry. It passes each captured identity key (IRK) straight
to Private BLE Device and never logs, stores or shows it; it sends nothing to
the internet and keeps no data of its own. See
[`PRIVACY.md`](../PRIVACY.md).
