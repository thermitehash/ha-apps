# Phone Pairing

## What it's for

Room tracking with Bermuda needs each iPhone's identity key (IRK) in
**Private BLE Device**. The pairing station (an AtomS3 Lite running the IRK
capture package, advertising as **WoodbinePair**) captures the key when a
phone pairs with it, and the app adds the phone to Private BLE Device on its
own. Phone Pairing is where you then **name** the device, say whether it's a
**phone, work phone, watch or iPad**, and decide **who carries or wears it**, on one
page. Apple Watches pair the same way as phones (Settings → Bluetooth on the
watch).

## Pairing a phone, watch or iPad

1. On the device: **Settings → Bluetooth → WoodbinePair → Pair**. Wait about
   10 seconds, then **ⓘ → Forget This Device** (forgetting doesn't affect
   tracking; the key never changes).
2. Within a minute Home Assistant shows a **Name the new phone** notification
   with a link to this page.
3. On the page, under **New**, the card with the matching **Paired** time:
   type a name, choose a **Kind** (typing a name fills in a guess: "…Watch"
   picks Watch), choose the **Owner** (a person, or **Nobody** for a shared
   device), **Save**. Kind and owner are required for a new device. The
   first time someone gets a device, pick a **colour** for them if they
   don't have one yet.

## Owner and home/away

Every device can have an **owner** (or **Nobody** for shared devices).
What the owner gets depends on the kind:

| Kind | Owner label | In the person's tracked devices (decides home/away) |
|---|---|---|
| Phone | yes | **yes** |
| Work phone | yes | no |
| Watch | yes | no |
| iPad or tablet | yes | no |
| Car (iBeacon) | yes (primary driver) | no |

**Last movement.** Each row shows, under Home/Away, how long ago the
device last changed room ("moved 12m"), from Bermuda's Area sensor; "not
seen 10h" means Bermuda hasn't heard it for that long. A device Bermuda
doesn't track (a car) shows its last home/away change instead.

**Car beacons.** A beacon powered by a car (an iBeacon, such as a Blue
Charm USB beacon) shows under **Tracked → Other Bluetooth beacons** once Home
Assistant's iBeacon integration has found it. **It's a car** opens a short
form: name, and the **primary driver** (or Nobody). Saving gives the device
the **Car** label and the driver's owner label, so the floor plan shows it in
their colour. A car is never put in anyone's tracked devices: a car parked at
home says nothing about who is home. **Not a car** (in its edit form) takes
both labels off again; the iBeacon integration keeps tracking it. Other
beacons (a neighbour's, a stranger's) stay in the list; leave them alone.
A Tesla advertises its own iBeacon, shown as "Tesla (car's own
Bluetooth)". Beacons unavailable for more than 7 days are hidden.

Why only the phone: Home Assistant marks a person **home whenever any of
their Bluetooth trackers is home**, ahead of their GPS (Companion app)
location. A watch on its charger, a work phone in a drawer or an iPad on the
couch would keep the person "home" all day while they're out. The phone is
the device that leaves the house with you, so it (plus the Companion app's
GPS) is what decides home/away.

The owner is stored as an `Owner: <name>` label on the device (created the
first time; found again by the `[phone-pairing owner <person id>]` tag in
its description, so renaming the label is fine). One device of each kind per
owner: owning two of the **same kind** (two phones, two watches) shows a
warning until one is set to Nobody, its kind is corrected, or it's removed.

**Person colours:** each person has a colour, stored as the colour of their
`Owner:` label (so the floor plan dashboard and Home Assistant's label chips
use the same one). Tap a person's initials under **Tracked** to change it.
Defaults: Adeline blue, Eleanor deep orange, Heather purple, Jenna green;
anyone else is asked the first time a device is given to them. Changing the
label's colour in Settings → Labels works too.

**Upgrading from 0.2.x:** when the app starts it checks every person's
tracked devices. Each Private BLE device there gets that person's owner
label, and any that isn't a phone (by its kind label, or its name) is taken
out of the person's tracked devices. The app log lists each change, for
example "Heather's Apple Watch (watch) no longer decides Heather Smith's
home/away". It runs at every start, so a watch added to a person by hand in
Settings → People is moved back to owner-only on the next restart.

## How a person's location is decided

**Home or away** (the `person.*` entity): Home Assistant's own rule over the
person's tracked devices, which are now their **phone's** Bluetooth tracker
and the Companion app. Home while the phone is heard at home; away when the
phone isn't heard and the Companion app's GPS says away. Watches, work phones
and iPads never change it.

**Which room** (planned, needs the Bermuda room proxies): each owned device
has a Bermuda area. A person's room is the area of their best device right
now, in this order (Heather, 2026-12-08):

1. **Watch, if it's being worn**: its area or distance changed in the last
   10–15 minutes. A watch on a charger doesn't move, so it drops out.
2. **Personal phone.**
3. **Work phone.**
4. **iPad or tablet.**

Within that order, a device only counts if it's in the house (its Bermuda
area isn't unknown or away). Example: Heather wearing her watch in the
kitchen with her phone on the bedroom nightstand → kitchen. Watch on the
charger, phone in her pocket in the office → office (the watch hasn't moved,
so the phone wins). Rooms are only shown while the person is home.

The page model (`/api/phones`) carries this order as `room_priority`
(`["watch_moving", "phone", "work_phone", "tablet"]`) and the kind that
decides home/away as `home_away_kind`, so the room logic has one source.

## Device kind

Each device is a **Phone**, **Work phone**, **Watch** or **iPad or
tablet**. Saving stores it as a Home Assistant label on the device (`Phone`,
`Work phone`, `Watch` or `Tablet`,
created the first time it's needed; an existing label with that name is
reused). Automations can read it, for example
`device_attr(device_id('device_tracker.private_ble_device_xxxxxx'), 'labels')`.

A device without one of those labels (anything saved before 0.3.0) gets its
kind from its name: "watch" → Watch, "iPad" or "tablet" → iPad or tablet,
"work" → Work phone, anything else → Phone. Its card says "(from its name)"
until you **Edit** and **Save** it.

## The reminder automation

**IRK Capture: remind to name tracked phones** raises "Name the new device"
for unnamed devices and `phone_dup_<person>` when a person has two tracked
devices. From 0.3.0 its duplicate check should use the same rule as the page
(owned devices, one per kind). The updated automation is in
[`automations/remind-to-name-tracked-phones.yaml`](automations/remind-to-name-tracked-phones.yaml):
open the automation, **⋮ → Edit in YAML**, replace everything with that file's
contents, **Save**. Same id and notification ids, so open notices update in
place.

## Replacing a phone

Pair the new phone and name it. On the old phone's card under **Tracked**,
press **Remove**: it's unlinked from its person and its Private BLE Device
entry is deleted. If you remove the wrong one, pair it again.

Pairing the same phone again is harmless: the app reports it as already
tracked and nothing changes.

## What it needs

- Home Assistant OS / Supervised, Core 2026.11 or later.
- The **Private BLE Device** integration (added automatically by the first
  captured phone).
- For automatic adding: the pairing station (see
  [`esphome/ble-presence/README.md`](https://github.com/thermitehash/ha-apps/blob/main/esphome/ble-presence/README.md))
  with **Allow the device to perform Home Assistant actions** ticked on its
  ESPHome entry. Without it, add phones in Private BLE Device by hand; they
  still show up here to be named.

## Options

| Option | Default | |
|---|---|---|
| `auto_add` | `true` | Add each phone the station captures to Private BLE Device (see below). |
| `log_level` | `info` | `debug`, `info`, `warning` or `error`. |

## Pairing station card

At the bottom of the page, one card per station (any ESPHome device with the
IRK capture component): whether it's online and advertising, its Bluetooth
name (**Rename**: 1–12 letters, numbers, spaces, `-` or `_`), **Start / Stop
advertising** and **New address** (use it if a phone can't see the station).
Flashing, firmware updates and the "Allow the device to perform Home Assistant
actions" checkbox stay in ESPHome Builder and the ESPHome integration.

A name set here lasts until the station restarts; the `ble_name` in its YAML
is what it comes back with.

## Adding captured phones

With **Add captured phones automatically** on, the app listens for the
station's `esphome.irk_captured` event. For a verified capture it:

1. waits 10 seconds, presses the station's **Refresh BLE Identity** and puts
   its **BLE Device Name** back, so the next phone (or one that paired before)
   sees a fresh WoodbinePair;
2. adds the key through Private BLE Device's setup flow, retrying every 30
   seconds for up to 10 minutes while no Bluetooth scanner has heard the phone;
3. notifies you only if the phone was already tracked, wasn't accepted (with
   the reason) or the capture couldn't be verified.

The key is never logged, stored or shown.

## Moving from the automation

Before 0.2.0 the adding was done by an automation with two `rest_command`
entries and a long-lived token. Once 0.2.0 is installed and a pairing has
worked, delete the automation **IRK Capture: auto-add captured phones to
Private BLE Device**, the `irk_flow_start` and `irk_flow_submit` entries under
`rest_command:`, the `ha_api_auth` line in `secrets.yaml`, and the token
(Profile → Security → Long-lived access tokens). Keep **IRK Capture: remind to
name tracked phones**: it raises the "Name the new phone" notification.

## How it works

The page is served through ingress only (connections from anything but the
Supervisor's ingress proxy are refused) and every change needs the token the
page was loaded with. The app uses Core's websocket API with the Supervisor
token: `config/device_registry/update` (name and kind label),
`config/label_registry/create` (the first time a kind is used),
`person/update` (tracked devices) and, for **Remove**, Core's REST call that deletes a config entry.
Nothing is cached; the page re-reads Home Assistant every 10 seconds while
it's visible and you're not typing.
