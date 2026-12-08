# Phone Pairing

One page in the Home Assistant sidebar to name the phones, watches and iPads
captured by the IRK pairing station (**WoodbinePair**, see
[`esphome/ble-presence/`](../esphome/ble-presence/)) and link each one to a
person, or to nobody.

| Light | Dark |
|---|---|
| ![Devices grouped by person, light](../docs/screenshots/phone-pairing-390-people-light.png) | ![Devices grouped by person, dark](../docs/screenshots/phone-pairing-390-people-dark.png) |
| ![Phone Pairing at 390×844, light](../docs/screenshots/phone-pairing-390-watch-light.png) | ![Phone Pairing at 390×844, dark](../docs/screenshots/phone-pairing-390-watch-dark.png) |

- **New** lists devices just added to Private BLE Device, newest first, with
  the time they were paired (one phone pairs at a time, so the time tells
  them apart). Type a name, check the **Kind** (Phone, Work phone, Watch or
  iPad or tablet; it follows the name), pick the person who carries or wears it,
  **Save**: the device is renamed, labelled and linked in one step.
- **Owner for every device, home/away from the phone only**: a person can
  own a phone, a work phone, a watch and an iPad. Only the phone goes into
  their tracked devices, so a watch on its charger or an iPad on the couch
  never keeps them "home". The others are owner-only, for room tracking
  (worn watch first, then phone, work phone, iPad).
- **Kind and owner are required** when naming a new device (owner can be
  Nobody).
- **Person colours**: tap a person's initials to pick their colour (stored
  on their `Owner:` label, shared with the floor plan dashboard).
- **Car beacons**: claim an iBeacon as a car and pick its primary driver
  (Car label + owner label; never decides home/away).
- **Nobody (shared device)** keeps a device tracked (its room
  still shows) without linking it to a person, so a device left at home never
  marks anyone home.
- **Tracked** groups named devices by person in a compact list (one row
  each, with an icon per kind: phone, work phone, watch, iPad) and
  **Nobody (shared)** last. The pencil opens the edit form, where
  **Remove** stops tracking a replaced phone (unlinks it and deletes
  its Private BLE Device entry; pairing again brings it back).
- A person owning two devices of the same kind (two phones, two watches)
  gets a warning on the page.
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
reads the device, entity and label registries, people and states, and writes
only the device name, its kind and owner labels, people's tracked devices (phones
only), adds captured phones to Private
BLE Device, presses the station's refresh button and (on **Remove**) deletes a
Private BLE Device entry. It passes each captured identity key (IRK) straight
to Private BLE Device and never logs, stores or shows it; it sends nothing to
the internet and keeps no data of its own. See
[`PRIVACY.md`](../PRIVACY.md).
