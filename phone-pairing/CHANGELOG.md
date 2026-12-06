# Changelog

## 0.2.1

- **Fix: the page showed "Connection closed (ERROR)" on a real Home
  Assistant.** Its list of states and registry entries is larger than the
  4 MiB the websocket client accepted by default; the limit is lifted.

## 0.2.0

**The app adds captured phones itself: no token, no REST commands, no
auto-add automation.**

- Listens for the pairing station's `esphome.irk_captured` events. For a
  verified capture it gives the station a new Bluetooth address (keeping its
  name, so phones that paired before still see it) and adds the phone to
  Private BLE Device, retrying for up to 10 minutes until a Bluetooth scanner
  has heard it.
- Notifications only when something needs you: "Phone already tracked",
  "Phone not added" (with the reason) or "Phone capture not verified". The
  key is never logged or shown.
- **Pairing station card**: online / advertising status, Bluetooth name
  (rename), **Start / Stop advertising** and **New address**, so the station
  never needs its ESPHome device page. After each capture the app also turns
  advertising back on if the station switched it off (it does after 10
  phones since boot).
- New option **Add captured phones automatically** (`auto_add`, on by
  default).
- Replaces the `irk_flow_start` / `irk_flow_submit` REST commands, the
  `ha_api_auth` secret and its long-lived token, and the "auto-add captured
  phones" automation. Remove those after installing 0.2.0 (DOCS.md, "Moving
  from the automation").

## 0.1.0

**First release: name captured phones and link them to people on one page.**

- **New**: devices just added to Private BLE Device, newest first, with the
  time they were paired. Name + person (or Nobody) + **Save** renames the
  device and sets the person's tracked devices in one step.
- **Tracked**: named devices with who carries them and home/away; **Edit**,
  and **Remove** for replaced phones (unlinks and deletes the Private BLE
  Device entry).
- Warning when a person is linked to more than one tracked device.
- Ingress only, CSRF-protected writes, light and dark, 390 px wide and up.
