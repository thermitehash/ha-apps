# Changelog

## 0.4.9

**Stock updates no longer wait up to an hour for Grocy.**

- **Missed stock updates fixed.** If an item arrived or left at the exact
  moment Pantry Hub was checking its list of Grocy updates and finding it
  empty, the new update was saved but not sent until the next update or up
  to an hour later. It's now sent right away. No update was ever lost, only
  late.
- No settings, page, reader or firmware changes.

## 0.4.8

**Unload the whole order without duplicates, name new barcodes on the spot,
skip tags for fridge and freezer items.**

- **Unload counts against Kroger deliveries.** Scanning an item that's
  already in Just bought from a Kroger order (still to tag, or tagged /
  booked with Not tagging in the last 24 hours) counts it against that
  delivery: "on your Kroger order (2 of 4 scanned)". Before, each scan added
  a second Just bought row, and booking both put the item in Grocy twice.
  Only scans beyond the delivered quantity add a new row.
- **New barcode prompt.** A scan that finds no product (station or phone)
  pops up **New barcode** right away: type what it is, pick Pantry / Fridge
  / Freezer, **Add to Grocy**. The product is created and the scans that
  waited for it are booked. **Later** keeps it under Tags (now with **Name
  it** instead of a link to Grocy); **Not food: ignore** drops it.
- **Fridge and freezer** (Settings, off by default): items whose Grocy
  location is a fridge or freezer, or that Kroger calls refrigerated or
  frozen (Kroger Restock 0.18.4+), never wait for tags. Deliveries are added
  to Grocy at once and Unload adds them as you scan, at their own fridge or
  freezer location.
- **`switch.pantry_hub_unload`**: Unload on/off from Home Assistant. The
  Kroger Restock card (0.18.4) shows it next to the order progress.
- **Best-by dates while unloading (optional).** Under each item you scan
  (in the Unloading card and under the phone camera) pick **1 week**, **2
  weeks**, **1 month**, **3 months**, **1 year** or a date. Units of that
  product already in Grocy from the last 2 days get the date at once; units
  booked in the next 24 hours (Not tagging, a tag linked at the station)
  get it too.
- **No more "expired" groceries the morning after.** Without a chosen date
  and with no default best-before days on the product, units were booked by
  Grocy as expiring *today*. They are now booked as "never expires"
  (2999-12-31), like Grocy's own "-1" default.
- "Waiting for tags" said "until today" for every product; it now shows the
  real end date (tomorrow, a weekday or a date).
- No reader, presence or firmware changes.

## 0.4.7

**Scanner buttons: choose what each button gesture does** (linking station
firmware 0.5.0).

- Six gestures (single, double, triple, quadruple press, short hold, long
  hold), each set to one of nine actions: Nothing, Status check, Unload
  on/off, Link tags on/off, Stock-take on/off, Print grocery list, Print
  instructions, Sync Kroger cart now, Send event to HA. Duplicates are
  allowed.
- Defaults: single = Status check, double = Unload, triple = Link tags,
  quadruple = Print instructions, short hold (2 s) = Print grocery list,
  long hold (5 s) = Stock-take. **These differ from 0.4.x** (double-click
  was link mode, triple-click Unload, a short press printed, hold 1–6 s
  synced the cart, hold 6 s Stock-take).
- **Settings → Scanner buttons**: a row per gesture with how to do it, the
  action, what it does and a note where relevant; **Try it** runs the
  action once from the page; hold times; **Reset to defaults**. The
  scanner keeps the settings and shows them in Home Assistant too (selects
  and number entities); a change on either side shows on the other.
- **Print instructions** prints a how-to sheet built from the current
  button settings (Pantry Hub prints it through Home Assistant,
  `tiny_press.print_text` by default). `script.print_kroger_scanner_instructions`
  can call the same path.
- Always: a single press inside Unload, Link tags or Stock-take leaves it
  (cyan flash); letting go of a hold before the short-hold time does
  nothing. The LED turns white at the short-hold time and amber at the long
  one while you hold.
- Firmware 0.5.0 also: Status check (green / red, with a **Status check**
  sensor), an **RFID reader** sensor (Link tags blinks red twice when the
  reader doesn't answer), and the cart sync also rechecks out-of-stock
  items.
- No reader, presence or stock-logic changes.

## 0.4.6

**Products without RFID tags.** Salt, spices, bulk items and anything else
you'll never tag can now be set to **No tags**, per product.

- A No-tags product never shows under "Waiting for tags" or "In Grocy, not
  tagged", never books a tag allowance, and is ignored by the reader. A tag
  still linked to one is listed as a conflict (Tags page and the health
  line) and isn't counted.
- Its stock changes only through **Unload** (added as a purchase straight
  away), **Stock-take** (Pantry location only), the new manual actions and
  Kroger deliveries.
- **Kroger deliveries of a No-tags product are added to Grocy
  automatically** (no tag will ever confirm them): a purchase with Kroger's
  quantity and price, Pantry location. Just bought shows "Added to Grocy (No
  tags)" with **Undo** for a day, then clears. Unloading the same product
  within 6 hours of pickup counts down the "items from your Kroger order"
  prompt without adding it again. Items Kroger Restock reports as shorted or
  substituted aren't added (or the purchase is undone if the report comes
  later).
- **Pantry page**: No-tags rows show a "No tags" label with **−** / **+**
  (use one / add one) and **Used up** (all of its Pantry stock), each with
  a 5-second **Undo**. Filter chips: All / Tagged / No tags.
- **Use items** (Pantry page): scan with the phone camera or type a barcode;
  each scan takes one No-tags unit out of the Pantry. Not on the station.
- **Setting it**: "Never tag this product" in **Not tagging** (Just bought),
  in a linked tag's **⋯** menu, or select products under "In Grocy, not
  tagged" and **Set to No tags**. Switching to No tags unlinks its tags
  (kept in history) and clears its allowance; Grocy stock stays as it is.
- **Switching back** (Settings → Tracking → **Use RFID tags**): its stock
  shows under "In Grocy, not tagged" with **Tag them**, so tagging it never
  adds it twice.
- Settings shows how many products use each mode; `/api/state` has the mode
  per product (`tracking`).
- No firmware change; the reader and presence logic are unchanged apart
  from skipping these products.

## 0.4.5

- **Stopping never hangs.** Shutdown no longer depends only on cancelling
  its background loops: they also check a stopping flag, a cancel that got
  lost is repeated, and stopping is capped at about 10 seconds. If
  something still doesn't finish, Pantry Hub logs what was left and stops
  anyway, so Home Assistant never has to force-stop the app. (Found as a
  one-off test hang on macOS in 0.4.3's CI.)
- **Continuous reading is no longer silent.** With `reading_mode:
  continuous` (the test mode) the health line says so: "No door sensor:
  reading continuously (test mode)" when no door sensor is chosen, with the
  steps to switch to door mode.
- Linking station firmware 0.4.1: the pause between taps in a counted
  session is a setting ("Tag tap pause", 1–4 s, default 1.5 s); if the RFID
  module rejects the configured power (15 dBm), the station steps up to the
  lowest power it accepts and logs it.

## 0.4.4

Fixes two known gaps of 0.4.3.

- **No more swallowed new units.** Units counted in a stock-take, booked with
  Not tagging, or tagged from Grocy-only stock are now a capped **tag
  allowance** per product ("3 counted units still to tag"). The first reader
  arrival of each newly tagged unit uses one up and adds nothing; once it's
  used up, new tags add stock normally, even within the week (count 3,
  buy 2 more, tag all 5: the last 2 add stock). 0.4.3 matched any tag of the
  product for 7 days, so a genuinely new unit could be missed. The allowance
  still expires after 7 days. Booked units from 0.4.3 carry over with their
  quantities and dates.
- **Stock-take "Set" never touches other locations.** Lowering a product now
  consumes from the Pantry location explicitly (not spoiled) instead of a
  total inventory correction, which Grocy could take from the fridge or
  freezer. If the Pantry holds less than the drop, only what's there is
  consumed and the review says "Grocy still shows N in other locations".

## 0.4.3

- **Unload**: get groceries bought outside Kroger Restock (the Kroger app, in
  a store, another shop) into Pantry Hub. Start it with a **triple-click** on
  the linking station (slow green pulse) or **Start unloading** on the Pantry
  page, then scan each item. Each scan finds the Grocy product (any form of
  the barcode), or creates it from Kroger Restock's lookup (name, brand, size,
  picture), else from Grocy's barcode lookup, else lists it under "needs a
  product". Items land in **Just bought** (one row per barcode, +1 per scan)
  and work like Kroger deliveries: **Tag them** or **Not tagging** (booked
  without a price). Unload never adds anything to the Kroger cart. It ends
  after 3 minutes without a scan, with a single click, or **Stop unloading**.
- **Phone scanner**: **Scan barcode** uses the phone camera (the browser's
  barcode reader, or a bundled reader on browsers without one; nothing is
  loaded from the internet). Typing the barcode always works too. The camera
  needs Home Assistant opened over HTTPS.
- **Stock-take** for what's already in the pantry: **Start stock-take** on
  the Tags page, or hold the station button for 6 seconds (slow amber pulse).
  Scan each untagged unit once, or scan once and type how many. **Finish**
  shows a review (counted, Grocy, difference); **Set Grocy to the counts**
  books an inventory correction (no fake purchases or prices), **Add missing
  items as purchases** adds only what's missing. Products you didn't scan are
  left alone unless you tick "Products I didn't scan are gone". After
  applying, **Tag N** tags the counted items; their first reader arrival
  doesn't add them again.
- **In Grocy, not tagged** (Tags page): stock Grocy already has in the
  pantry without tags, with **Tag them**. Tagging it never adds it again.
- With Kroger Restock 0.17.3 or later, after a pickup the Just bought card
  shows "About 12 more items from your Kroger order — start unloading" (items
  Kroger Restock couldn't match), with the order's item count. It counts down
  as you unload within 6 hours of pickup, ignores products Kroger Restock
  already tracked in that order, and also appears for a pickup that happened
  while Pantry Hub was down. Older Kroger Restock versions: no prompt.
- Linking station firmware 0.4.0: triple-click Unload, hold 6 s Stock-take,
  single click leaves them; double-click (link mode) now waits 0.4 s to rule
  out a third click. Reflash to use the station for Unload / Stock-take; the
  phone scanner works without it.
- Checked again: opening Pantry Hub from the sidebar shows current data at
  once (new browser test with the page in a Home Assistant-style iframe).

## 0.4.2

Fixes the Kroger Restock integration. **0.4.1's product pictures and Just
bought matching didn't work against the real Kroger Restock (v0.17.2)**:
0.4.1 was built against a guessed contract.

- **Product pictures now work.** `kroger_restock.lookup_product` takes `upc`
  (or `product_id`), not `barcode`; 0.4.1 sent `barcode`, which Kroger Restock
  refuses (HTTP 400), so no picture was ever fetched. The scanned / Grocy
  barcode is now sent as `upc` (Kroger Restock normalizes UPC-A, EAN-13,
  UPC-E and padding itself).
- When Kroger has no product, its `reason` is used: `not_found`, `plu_code`
  or `not_a_product_barcode` → not asked again for 30 days; `rate_limited` →
  no lookups for an hour; `auth_failed` → lookups stop and Details (and the
  health list) say "Kroger Restock needs you to sign in again". Tap **Fetch
  missing pictures** after signing in to start again.
- **Just bought no longer creates duplicate Grocy products.** Kroger's `upc`
  has no check digit, so 0.4.1 never found the existing Grocy product
  (stored as the printed code, e.g. `049000028911`) and created a new one.
  Pantry Hub now uses Kroger Restock's printed `barcode` (or rebuilds the
  check digit from `upc`), and also tries the EAN-13 and Kroger 13-digit
  forms before creating a product. A product it creates gets the printed
  barcode, with the check digit. Kroger's `upc` and `product_id` are kept
  for reference.
- If 0.4.1 already created duplicates for you, merge or delete them in Grocy
  (they have a 13-digit barcode starting with `000`). Pantry Hub doesn't
  remove them.
- Rows already in Just bought from 0.4.1 get the rebuilt barcode
  automatically (database upgrade).

## 0.4.1

Needs the **Kroger Restock** integration for the new parts; without it
Pantry Hub works as before (Details says "Product pictures: Kroger Restock
not found.").

- **Product pictures**: when you link a barcode (station or web UI) and the
  Grocy product has no picture, Pantry Hub asks Kroger Restock
  (`kroger_restock.lookup_product`, only the barcode is sent), downloads the
  image, resizes it (600 px, JPEG) and stores it in Grocy as
  `pantryhub_<id>.jpg`. An empty product name or description is filled in
  too. Linking never waits for it; failures are retried in the background.
  Pictures you set yourself are never touched.
- **Fetch missing pictures** in Settings (and `button.pantry_hub_fetch_pictures`
  / `pantry_hub/pictures/press`): looks up every product Pantry Hub knows,
  one every 2 s, showing "12 of 40, 3 not found". Products Kroger has no
  picture for are skipped for 30 days.
- 40 px thumbnails in Pantry rows and linked tags, with a neutral icon when
  there's no picture.
- **Just bought**: Kroger deliveries (`kroger_restock_received` events, with
  a catch-up at start and after reconnects) show above "In the pantry" as
  "Just bought · 6 items to tag". **Tag them** puts the linking station into
  a counted link session (blue pulse; one tag per tap, "2 of 3 linked";
  already-linked tags are skipped; ends at the count or after 60 s). **Not
  tagging** removes the row and, with "Add to Grocy stock" (default), books
  the untagged units as a Grocy purchase with their price. If one of those
  units is tagged within 7 days, its pantry arrival doesn't add it again.
  Unknown barcodes get a Grocy product from Kroger's name, brand, size and
  picture. Rows fade into "Older" after 14 days and go after 30; nothing is
  ever booked automatically.
- Linking station firmware 0.3.0: accepts `pantry_hub/linking/<station>/start`
  `{"barcode", "count"}` for counted sessions. Reflash to use Tag them.
- The picture route is now `GET /api/picture/<id>` (cached for a day; the
  page adds a version so a new picture shows at once).

## 0.4.0

- **No more stale page**: opening Pantry Hub from the sidebar shows current
  data straight away, without pulling down to refresh. Pages and data are sent
  with `Cache-Control: no-store`, and the page refreshes itself every 3 s
  while visible (30 s in the background), and immediately when you come back
  to it. "Updated 3 s ago" shows how fresh it is; a banner appears if Pantry
  Hub stops answering.
- **New web UI** (same look as Laundry Hub, "Harvest & Clay" colours, light
  and dark): **Pantry** leads with one plain-language health line and what's
  in the pantry (grouped by product, with Grocy pictures); the diagnostics
  moved behind **Details**. **Tags** lists unlinked tags first, then linked
  tags (search, ⋯ menu), failed Grocy updates and barcodes without a product.
  **Settings** has a searchable door sensor picker, a big live **Door:
  OPEN/CLOSED**, and a **Check it** step that replaces the "Inverted"
  checkbox (same stored setting, so 0.3.x choices carry over).
- Every action works as before (unlink, relink, forget, dismiss, retry,
  consume now, dismiss review, resync, check now), without reloading the page.
- No change to reading, sweeps, Grocy sync or MQTT.

## 0.3.4

- Uses **aiochainway v0.4.0**: antenna/power enforcement now calls
  `UR4Client.ensure_config()` (read, write only what differs, read back,
  verify); Pantry Hub's own copy of that logic is gone. Behaviour is
  unchanged.
- **Dead port warning** (door mode): from per-antenna read counts of completed
  sweeps. With 2+ ports, a port with no reads in 5 sweeps while the others
  read 10+ times; with 1 port, no reads in 5 sweeps while tags were in the
  pantry. Raises "Antenna on port N gave no reads in 5 sweeps — check its
  cable and connection." and clears on that port's first read. Warning only.
- New `reader_activity` attributes: `per_port_reads_last_sweep`,
  `dead_ports`.

## 0.3.3

- **Reader antennas and power are enforced** (door mode). New options
  `reader_antennas` (default `[1]`) and `reader_power_dbm` (default 27,
  must be ≤ `max_reader_power_dbm` or the app refuses to start). On every
  new reader connection, before any inventory, the antenna mask and
  per-antenna power are read; if they differ they're set (antennas saved on
  the reader) and read back. A matching reader gets no writes.
- If the settings can't be applied or don't verify: no inventory,
  `reader_online` off, a "Reader antenna settings could not be applied"
  notification, and a retry on the normal schedule.
- New `reader_activity` attributes: `antennas_enabled`, `reader_power_dbm`,
  `config_applied`, `last_config_error`.
- Bench setup is `reader_antennas: [1]`; the final install with two SP11s is
  `[1, 2]`. Every enabled port must have an antenna connected.

## 0.3.2

- **Door sensor picker** in the web UI (**Settings**): a dropdown of every
  Home Assistant `binary_sensor` (door, garage door, opening and window
  sensors first) with friendly name, entity id and current state. The
  choice is stored in the app's database.
- `door_entity` in the app options still wins when set; the Settings page
  and the `reader_activity` attributes (`door_entity_source`) show which
  source is in use.
- **Door mode without a door sensor** no longer refuses to start: it runs in
  a "needs door sensor" state (sweeps every `closed_sweep_interval_s`, a
  banner in the web UI and a persistent notification linking to it).
- `door_entity` is checked when you save the configuration
  (`binary_sensor.…` or empty), so typos fail there instead of at start.
- Without a Home Assistant token (local development) the app no longer
  refuses to start; the door stays unknown.
- **Inverted** checkbox next to the door picker, for sensors that report
  `on` when closed and can't be changed at the device. The Settings page
  shows the live interpreted and raw state (`Door: open (raw: on)`).
- A saved door sensor that no longer exists in Home Assistant gets its own
  notification: "Saved door sensor … not found in Home Assistant (renamed or
  deleted?)", instead of the generic "unavailable" text.
- Fixed: switching to another door sensor while the door was already
  unknown never started the 2-minute "unavailable" notification timer.

## 0.3.1

- Uses **aiochainway v0.3.0**. Every reading window is an
  `async with client.inventory(duration=…)` block, and a sweep counts toward
  departures only if aiochainway reports it **completed** (the duration
  elapsed). Pantry Hub's own completion guesswork is gone: a reader drop is
  `connection_lost` and an abort (door, "sweep now") is `stopped`. Neither
  counts as a miss. A missing stop acknowledgement doesn't stop a sweep
  counting; it is logged.
- New option `reader_connection`: `per_window` (default) connects for each
  window with `stop_on_connect` and 3 connect retries, then disconnects.
  `persistent` keeps one connection (60 s keepalive, automatic reconnect).
- `reader_online` between windows: connect + ping + disconnect every
  10 minutes while idle, skipped if a window ran in that time.
- `sensor.pantry_hub_reader_activity` gains a `reader_connection` attribute.

## 0.3.0

- **Door-driven reading** (new default, `reading_mode: door`): Pantry Hub
  drives the UR4 in **command mode over TCP** (aiochainway
  `inventory()`), from your pantry door sensor (`door_entity`, a Home
  Assistant `binary_sensor`). Door opens → continuous reading for
  `open_continuous_s` (600 s), then a `sweep_s` (45 s) sweep every
  `open_sweep_interval_s` (300 s). Door closes → one sweep, then stop.
  Closed → a sweep every `closed_sweep_interval_s` (3600 s). The reader's
  trigger mode is never used. The old auto/UDP behaviour stays available as
  `reading_mode: continuous`.
- **Departures from sweeps**: a present item departs after being missing
  from `depart_after_missed_sweeps` (2) completed sweeps in a row. A sweep
  only counts if the reader stayed online for the whole window; aborted
  sweeps never count as misses. The `depart_after_s` timer now counts only
  continuous reading time (paused while the reader is idle).
- **Door sensor unavailable**: falls back to the closed-door sweep schedule
  (never treated as open) and raises a persistent notification in Home
  Assistant, dismissed when the sensor reports again.
- **Restart**: one sweep at start; nothing departs until 2 sweeps have
  completed.
- New entities: `sensor.pantry_hub_reader_activity` (idle / continuous /
  sweep), `sensor.pantry_hub_last_sweep`, `button.pantry_hub_sweep_now`.
- The reader's MAC (from its UDP 1111 announcements) is added to the device
  identifiers; fallback `host:port`.
- **Breaking**: `door_entity_topic` (MQTT) is replaced by `door_entity` (a
  Home Assistant entity); the app now uses the Home Assistant API.
- **In-stock session at the linking station** (mode card): print
  `docs/mode-card-in-stock.pdf`. In link mode, scan it to start an
  "already in stock" session: the pulse turns from dim blue to dim amber and
  every link is sent with `"in_stock": true`. Scan it again, double-click,
  or leave link mode idle for 60 s to end it. Needs the linking station
  firmware 0.2.0.

## 0.2.0

- **Already in stock** (existing stock): link a tag with "already in stock"
  (web UI checkbox, or `"in_stock": true` in the linking station's barcode or
  tag message) when Grocy already counts that unit. The add for its current
  arrival (or the next one, if the tag isn't in the pantry yet) is skipped;
  when it leaves, one unit is still consumed. Later arrivals behave normally.
  Off by default.
- **No double consume**: a consume that may have reached Grocy but has no
  stock entry id to check is no longer sent again. It's marked for review,
  counted in the Grocy queue sensor (`failed`, plus a new `review`
  attribute), listed in the web UI with **Consume now** / **Dismiss**, and
  included in the resync report.
- **Item left before its add reached Grocy**: before a queued (or retried)
  add is replayed, the hub checks that the item is still in the pantry. If
  that arrival has already departed, the add and its consume are both
  cancelled (net zero) and logged.
- Database schema 2 (adds two columns; a 0.1.0 database is migrated
  automatically).

## 0.1.0

First release.

- Chainway UR4 auto-mode UDP reads (via `aiochainway` 0.2.0) drive a per-tag
  presence state machine: unknown → arriving → present → missing → departed.
- Linked tags add one unit to Grocy when they arrive in the pantry and
  consume that same unit when they leave. Changes go through a journal that
  survives restarts, retries with backoff, and never adds an arrival twice.
- Linking over MQTT: scan a barcode on the linking station (the reflashed
  Kroger wall scanner in link mode), hold the tagged item near its RFID
  unit, done.
- Home Assistant entities over MQTT discovery: reader online, present tags,
  unlinked tags, Grocy queue, last link, resync differences, item event,
  resync button.
- Ingress web UI: status, links (unlink/relink), unlinked tags, barcodes that
  need a Grocy product, failed operations with retry.
