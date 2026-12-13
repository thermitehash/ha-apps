# Woodbine floor plan card

A Home Assistant dashboard card that shows a simplified plan of each floor
with a marker where each tracked device is right now. The screenshots use the
made-up house in `example-dashboard.yaml`.

![Stacked, light](screenshots/stacked-390-light.png)
![Stacked, dark](screenshots/stacked-390-dark.png)

- **Room level today.** Every Bermuda `sensor.<device>_area` is found
  automatically and drawn in the room for its Home Assistant area. Several
  devices in one room sit side by side; more than fit show as "+N".
- **Exact spots later.** If the sensor (or the entity named in `position`)
  has numeric `x`, `y`, `z` attributes in feet, the marker is drawn at that
  spot, on the floor picked by `z`. Coordinates are the ones in
  your `floors:` geometry (feet; x along the front, y toward the back, z above
  the main floor), the same frame you use for your Bluetooth proxy anchors.
- **Colour = person, icon = kind.** Owner and colour come from the Phone
  Pairing "Owner: <name>" label, kind from its kind label (Phone, Work
  phone, Watch, Tablet; also Car, Trash can, Recycling). Bermuda makes its own
  device for each phone, so the card also reads the labels of the Private BLE
  Device device that shares its identifier (needs an admin user; otherwise
  label the Bermuda device too). Without labels, owner and kind are guessed from
  the device name ("Alex's iPhone").
- **Still ring.** A dashed ring marks a device that hasn't moved for
  `still_after` minutes (15 by default): no room change, and its Bermuda
  distance (the device's Bermuda distance sensor) shifted less than `move_threshold`
  (median per third of the window, so signal jitter doesn't count as moving).
  Likely set down, not carried. Same rule as Phone Pairing's "worn" watch.
- **One stack per person per room.** A person's devices in the same room
  share one marker with a count. The top icon follows presence priority: a
  worn (moving) watch, then personal phone, work phone, tablet; a watch
  lying still drops to the bottom. Tap a stack to fan it out, tap a device
  for its info, tap anywhere else to restack. `stack: false` shows every
  device.
- **No flicker.** With few Bluetooth scanners, Bermuda can flip a device
  between two rooms every minute. The marker shows the room the device spent
  the most time in over the last `settle` minutes (10 by default), so a
  brief flip doesn't move it. More room proxies are the real fix.
- **Signal details.** Hover a marker (or read the line under each device in
  the list, which phones show since they have no hover) for the distance to
  the nearest room sensor and which sensor that is, its signal in dBm
  (strong from -65, fair to -80, weak below), when it was last heard, and
  how long it has been in this room; for a device off the plan, the last
  room it was seen in. Needs Bermuda's "Nearest RSSI", "Nearest Scanner"
  and "Area Last Seen" sensors, which Bermuda creates disabled: enable them
  per device (Settings > Entities). Without them only the distance shows.
- **Long-press a room to open it.** Hold a room for half a second (it
  tints while you hold) to jump to the dashboard view that has that area's
  Area card, or to the card's own tap target when it has one. A room with no
  Area card says so. The card reads your dashboards once per page load to
  find them, which needs an admin user; `area_dashboards` limits the search,
  and a room's `navigation_path` overrides it. `hold_action: false` turns it
  off.
- Tap a marker or a row for the device's history. Away / not seen devices
  are listed under "Not on the plan". Follows the HA theme (light and dark).

## Install

1. Copy `woodbine-floor-plan-card.js` to `/config/www/`.
2. Settings > Dashboards > ⋮ > Resources > Add resource:
   `/local/woodbine-floor-plan-card.js?v=0.1.3`, JavaScript module.
3. Add a dashboard and paste `example-dashboard.yaml` in the raw configuration
   editor, then replace `floors:` with your own house.

The house layout lives only in the dashboard config, which Home Assistant
serves to signed-in users. Don't put it in a file under `/config/www`:
everything there is readable without signing in.

## Options

| Option | Default | What it does |
|---|---|---|
| `title` | `Where devices are` | Card heading (empty to hide) |
| `layout` | `stacked` | `stacked` = all floors, `tabs` = one floor with a switcher |
| `floors` | required | Floors top to bottom, see below |
| `default_floor` | middle floor | Floor shown first with `layout: tabs` |
| `entities` | all Bermuda area sensors | List of entity ids, or objects with `entity`, `name`, `owner`, `kind`, `icon`, `color`, `position` |
| `exclude` | `[]` | Entity ids to leave out |
| `colors` | auto | Owner name to colour, e.g. `{Alex: "#7c3aed"}` |
| `still_after` | `15` | Minutes without moving before a marker gets a dashed ring (left somewhere, not being carried); `0` turns it off |
| `move_threshold` | `8` | Shift in the median Bermuda distance (its unit, compared across thirds of the window) that counts as moving within a room |
| `stack` | `true` | One marker per person per room with a device count, instead of one per device |
| `settle` | `10` | Minutes: a marker shows the room its device spent the most of this window in, so it doesn't flicker between rooms; `0` = live |
| `show_list` | `true` | List of devices under the plans |
| `hold_action` | `true` | Long-press a room to open the view with its area's Area card |
| `area_dashboards` | every dashboard | Dashboard url_paths to look for Area cards in, first match wins, e.g. `[home-dashboard]` |

### `floors`

```yaml
floors:
  - id: main
    name: Main floor
    z_min: -3            # lowest z (ft) that counts as this floor, for x/y/z positions
    outline: [[0, 0], [40, 0], [40, 28], [0, 28]]   # exterior walls, drawn bold
    stairs: [18, 10, 22, 20]                        # xmin, ymin, xmax, ymax
    rooms:
      - name: Kitchen          # label; leave out to use the area's name
        area: kitchen          # Home Assistant area_id; devices in it go here
        rect: [0, 18, 18, 28]  # or poly: [[x, y], ...] (+ marker_rect: where markers sit)
      - name: Porch
        rect: [10, -6, 30, 0]
        style: porch           # porch | open (open to below) | solid | closet
        # label_at: [x, y]     # move the label; label: false hides it
        # navigation_path: /my-dash/porch   # where a long press goes, instead of the area's Area card
```

Two rooms can share an area (for example an open dining area mapped to the
kitchen's area): devices go to the first one listed.

## Smoke test

```
cd smoke && npm i --no-save @mdi/js@7 && node run.js
```

`CARD_JSON=<card config as JSON> OUT=<dir> node run.js` renders your own
floors instead. Renders sample data at 390×844 in light and dark, both layouts, fails on a
page error or horizontal overflow, checks x/y placement, and refreshes the
screenshots.

## Privacy

Runs entirely in the browser from Home Assistant's own state. Nothing leaves
the house, and the card file holds no floor plan: yours stays in your
dashboard config.
