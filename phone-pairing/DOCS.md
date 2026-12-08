# Phone Pairing

## What it's for

Room tracking with Bermuda needs each iPhone's identity key (IRK) in
**Private BLE Device**. The pairing station (an AtomS3 Lite running the IRK
capture package, advertising as **WoodbinePair**) captures the key when a
phone pairs with it, and the app adds the phone to Private BLE Device on its
own. Phone Pairing is where you then **name** the device, say whether it's a
**phone, watch or iPad**, and decide **who carries or wears it**, on one
page. Apple Watches pair the same way as phones (Settings → Bluetooth on the
watch).

## Pairing a phone, watch or iPad

1. On the device: **Settings → Bluetooth → WoodbinePair → Pair**. Wait about
   10 seconds, then **ⓘ → Forget This Device** (forgetting doesn't affect
   tracking; the key never changes).
2. Within a minute Home Assistant shows a **Name the new phone** notification
   with a link to this page.
3. On the page, under **New**, the card with the matching **Paired** time:
   type a name, check **Kind** (it follows the name: "…Watch" picks Watch),
   pick the person, **Save**.

## Who to link

Link to a person the phone they **always carry** and, if they wear one, their
**watch**. One device of each kind per person: a phone plus a watch is the
normal case for someone who often leaves the phone in another room. Pick
**Nobody** for:

- work phones that sometimes stay at home,
- shared iPads and other left-behind devices.

Those still show which room they are in (Bermuda), but never mark anyone home.
If a person ends up linked to two devices of the **same kind** (two phones,
two watches), the page shows a warning until one is set to Nobody, its kind is
corrected, or it's removed.

## Device kind

Each device is a **Phone**, **Watch** or **iPad or tablet**. Saving stores
it as a Home Assistant label on the device (`Phone`, `Watch` or `Tablet`,
created the first time it's needed; an existing label with that name is
reused). Automations can read it, for example
`device_attr(device_id('device_tracker.private_ble_device_xxxxxx'), 'labels')`.

A device without one of those labels (anything saved before 0.3.0) gets its
kind from its name: "watch" → Watch, "iPad" or "tablet" → iPad or tablet,
anything else → Phone. Its card says "(from its name)" until you **Edit** and
**Save** it.

## The reminder automation

**IRK Capture: remind to name tracked phones** raises "Name the new device"
for unnamed devices and `phone_dup_<person>` when a person has two tracked
devices. From 0.3.0 its duplicate check should use the same one-per-kind rule
as the page. The updated automation is in
[`automations/remind-to-name-tracked-phones.yaml`](automations/remind-to-name-tracked-phones.yaml):
open the automation, **⋮ → Edit in YAML**, replace everything with that file's
contents, **Save**. Same id and notification ids, so open notices update in
place.

## Next: worn watches and room presence

Planned once Bermuda room proxies are installed: a watch counts as **worn**
when its Bermuda area or distance changed in the last 10–15 minutes (a watch
on a charger doesn't move), and a person's room follows whichever of their
phone or watch moved most recently. The device kind labels are what that
logic will key on.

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
