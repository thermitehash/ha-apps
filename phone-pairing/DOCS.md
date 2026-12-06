# Phone Pairing

## What it's for

Room tracking with Bermuda needs each iPhone's identity key (IRK) in
**Private BLE Device**. The pairing station (an AtomS3 Lite running the IRK
capture package, advertising as **WoodbinePair**) captures the key when a
phone pairs with it, and a Home Assistant automation adds the phone to Private
BLE Device on its own. Phone Pairing is where you then **name** the device and
decide **who carries it**, on one page.

## Pairing a phone or iPad

1. On the device: **Settings → Bluetooth → WoodbinePair → Pair**. Wait about
   10 seconds, then **ⓘ → Forget This Device** (forgetting doesn't affect
   tracking; the key never changes).
2. Within a minute Home Assistant shows a **Name the new phone** notification
   with a link to this page.
3. On the page, under **New**, the card with the matching **Paired** time:
   type a name, pick the person, **Save**.

## Who to link

Link a device to a person only if it's the device they **always carry**
(their main phone). Pick **Nobody** for:

- work phones that sometimes stay at home,
- iPads and other shared or left-behind devices.

Those still show which room they are in (Bermuda), but never mark anyone home.
If a person ends up linked to two tracked devices, the page shows a warning
until one is set to Nobody or removed.

## Replacing a phone

Pair the new phone and name it. On the old phone's card under **Tracked**,
press **Remove**: it's unlinked from its person and its Private BLE Device
entry is deleted. If you remove the wrong one, pair it again.

Pairing the same phone again is harmless: the automation reports it as
already tracked and nothing changes.

## What it needs

- Home Assistant OS / Supervised, Core 2026.11 or later.
- The **Private BLE Device** integration (added automatically by the first
  captured phone).
- For automatic adding: the pairing station and the two automations
  described in [`esphome/ble-presence/README.md`](https://github.com/thermitehash/ha-apps/blob/main/esphome/ble-presence/README.md).
  Without them, add phones in Private BLE Device by hand; they still show up
  here to be named.

## Options

| Option | Default | |
|---|---|---|
| `log_level` | `info` | `debug`, `info`, `warning` or `error`. |

## How it works

The page is served through ingress only (connections from anything but the
Supervisor's ingress proxy are refused) and every change needs the token the
page was loaded with. The app uses Core's websocket API with the Supervisor
token: `config/device_registry/update` (name), `person/update` (tracked
devices) and, for **Remove**, Core's REST call that deletes a config entry.
Nothing is cached; the page re-reads Home Assistant every 10 seconds while
it's visible and you're not typing.
