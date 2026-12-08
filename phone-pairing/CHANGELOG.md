# Changelog

## 0.3.5

- **Live movement stands out** (Heather): a device that moved in the last
  15 minutes gets its row lightly shaded in its owner's colour and a bold
  "moved …" time; older movement and "not seen" stay plain grey.

## 0.3.4

- **Time since last movement on each row** (Heather): under Home/Away,
  "moved 12m" = when the device last changed room (Bermuda's Area sensor,
  matched to the Private BLE device by address, which never reaches the
  page); "not seen 10h" while Bermuda can't hear it. Without a Bermuda
  sensor (cars) it's the last home/away change. Updates with the page.
- **"Car beacons" is now "Other Bluetooth beacons"**: the iBeacon
  integration also hears beacons that aren't cars. A Tesla's own signal
  (Tesla's iBeacon UUID) is labelled "Tesla (car's own Bluetooth)", and
  beacons unavailable for over 7 days (cars that drove past) are hidden.
- **Device icons in their owner's colour** (Heather): once a person has a
  colour, their rows and header chips use it (white icon on their colour);
  Nobody's devices keep the kind colours.

## 0.3.3

- **Car beacons owned by their primary driver** (Heather). iBeacon devices
  (car beacons) are listed under **Tracked → Car beacons**; **It's a car**
  claims one: name, primary driver (or Nobody). It gets a new **Car** label
  (`mdi:car`) plus the driver's `Owner:` label, and shows under the driver
  with a car icon ("Car · never home/away"). Cars are never added to a
  person's tracked devices, and a driver can have more than one car without
  a warning. **Not a car** takes the labels off (nothing is deleted).
- A "Choose …" error clears once the missing answer is picked.

## 0.3.2

- **Compact device list** (Heather: "could be more condensed"). Each
  person's devices sit in one card, one row per device: kind icon, name, a
  short line ("Phone · sets home/away", "Watch · rooms only"), Home/Away and
  a pencil. The pencil opens the form in place; **Remove** moved into it.
  Smaller person headers.
- **Icons match the floor plan dashboard** (Heather's picks): Material
  Design Icons `cellphone`, `briefcase` (work phone), `watch-variant` and
  `tablet`, in each kind's colour.
- "(from its name)" is now "(guessed)".
- **Person colours** (Heather). Tap a person's initials to pick one of 17
  colours; it's stored as the colour of their `Owner:` label, which the floor
  plan dashboard uses too. Defaults on first start: Adeline blue, Eleanor
  deep orange, Heather purple, Jenna green. New `POST
  /api/people/<id>/color`.
- **Required on add** (Heather): a new device needs a **Kind** and an
  **Owner** (a person or Nobody) before it saves; both start at
  "Choose…". Giving a device to someone without a colour asks for one.
- The 10-second refresh no longer wipes a half-filled new-device form when
  only the dropdowns or a colour were picked.

## 0.3.1

- **Tracked devices grouped by person.** Each owner gets a header with their
  initials and a small icon for every kind they own (phone, work phone,
  watch, iPad), then their devices, phone first. Unowned devices are under
  **Nobody (shared)**. Each card has its kind icon and one line: kind plus
  whether it decides home/away, is owner-only, or is room-only.
- **Fix in `automations/remind-to-name-tracked-phones.yaml`**: the duplicate
  check never fired, because Home Assistant stored the `theirs` and
  `conflicts` variables sorted, so `conflicts` was worked out before
  `theirs` existed. They're now separate steps. The app itself is
  unchanged; this is the version running on Woodbine since 2026-12-08.

## 0.3.0

**Watches, work phones and iPads: owners for all, home/away from the phone
only.**

- **Only a person's phone decides whether they're home.** Watches, work
  phones and iPads get an **owner** (an `Owner: <name>` label on the device)
  but are no longer put in the person's tracked devices, because Home
  Assistant keeps a person "home" while any of their Bluetooth trackers is
  home: a watch on its charger would hide that you left.
- **On start, devices linked before 0.3.0 are sorted out**: each gets its
  person's owner label, and any that isn't a phone is taken out of their
  tracked devices (on Woodbine: Heather's Apple Watch). Each change is in the
  app log.
- Cards say **Decides home/away** or **Owner only (room tracking)**; the form
  explains which before you save.
- The page model carries the room order Heather picked (worn watch, personal
  phone, work phone, iPad) for the room logic that comes with the Bermuda
  proxies; DOCS.md "How a person's location is decided".

- New **Kind** on every device: **Phone**, **Work phone**, **Watch** or
  **iPad or tablet**. It's saved as a Home Assistant label on the device
  (`Phone`, `Work phone`, `Watch`, `Tablet`; created the first time one is
  used), so automations can read it. Devices saved before 0.3.0 get their
  kind from their name ("…Watch" → Watch, "…iPad" → iPad or tablet, "…Work…"
  → Work phone, anything else → Phone) until you save them, and the card
  says "(from its name)".
- While you type a new device's name, Kind follows it ("Jenna's Apple Watch"
  picks Watch) until you choose a kind yourself.
- **Fix: the "only the device they always carry" warning fired for a phone
  plus a watch.** A person may own one device of each kind. The warning shows
  only for two of the same kind ("Jenna Smith is linked to 2 phones …").
- Cards say **Carried by** (phone), **Worn by** (watch) or **Used by**
  (tablet). Page copy covers watches and iPads.
- `automations/remind-to-name-tracked-phones.yaml`: the matching version of
  the "remind to name tracked phones" automation, whose `phone_dup_<person>`
  notice uses the same rule (owned devices, one per kind). Paste it over the existing
  automation (DOCS.md, "The reminder automation").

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
