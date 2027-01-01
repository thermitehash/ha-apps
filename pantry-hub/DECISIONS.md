# Pantry Hub: decisions made without asking

Decisions taken while building a release, one line of reason each, so they
can be reviewed and reverted. Newest release first.

## 0.4.9: Grocy updates sent right away

1. **The wake signal is cleared before the queue is read, not after.** An
   update journaled during the read sets it again, so the worker looks once
   more instead of sleeping for up to an hour.
2. **An update that arrives while a Grocy request is failing now triggers one
   immediate retry** instead of waiting out the backoff. An update arriving
   during the backoff wait already did that; the two cases now match.
3. **The hour-long idle wait stays.** With the signal fixed, a shorter wait
   would only hide a future bug of the same kind.
4. **The reading loop has a similar clear-then-wait and was left alone:**
   nothing can run between its planning step and the clear, so it can't miss
   a wake.

## 0.4.8: Unload without duplicates, New barcode prompt, fridge and freezer

1. **Root cause of the duplicates**: an Unload scan always added 1 to its own
   `unload` row, even when the same product sat in Just bought from the
   Kroger delivery. Booking both rows (Not tagging twice, or Tag + Not
   tagging) put the units in Grocy twice. Scans now count against the
   delivery first (`unload_matched`, the column No-tags deliveries already
   use); only scans beyond its quantity are new.
2. **Which deliveries count:** open rows up to 14 days old (they're still in
   Just bought, so it's the same item), and rows already tagged / booked
   within 24 hours. A Kroger row from two days ago doesn't swallow the same
   product bought again in a store.
3. **A delivery removed without adding stock** ("Not tagging" with "Add to
   Grocy stock" unticked) still counts the scan; it's rare and the row can't
   tell why it was closed. Listed under known gaps.
4. **Shorted, substituted or undone deliveries never count** (`auto_state`
   must be empty for tagged products).
5. **Unknown barcodes wait with their scans** (`needs_product.mode` and
   `pending`); creating the product books every waiting scan in the mode it
   was scanned in (Unload / Stock-take). A link-mode scan only creates the
   product (tag it again).
6. **The prompt is in the page, not a phone notification**: it needs no
   notify target and works on the phone already showing Pantry Hub. It pops
   for barcodes scanned in the last 15 minutes, once per scan; **Later**
   doesn't ask again until that barcode is scanned again.
7. **The product is created from what you type**, with the first quantity
   unit like products created from deliveries, at the location you pick
   (default Pantry). Kroger and Grocy's lookup plugin were already tried
   before the prompt.
8. **"Not food: ignore"** is the old **Dismiss**; "Create in Grocy" (a link
   to Grocy's form) is replaced by **Name it**, which opens the prompt.
9. **Fridge and freezer is a setting, off by default**, not a per-product
   mode: products aren't changed to No tags, so turning it off restores
   tagging; the reader and linked tags are untouched.
10. **Cold locations picked automatically**: Grocy's "is freezer" flag or a
    name matching fridge / refrigerat / freez / cooler / chest / ice box;
    the pantry location never counts. A manual choice is kept until **Pick
    automatically**.
11. **Kroger's temperature** comes from `kroger_restock.lookup_product`
    (new `temperature` field in Kroger Restock 0.18.4), asked once per
    product and only while the setting is on; "not found" is asked again
    after 7 days. Older Kroger Restock: Grocy locations only.
12. **Where cold items are booked**: their own Grocy location when it's a
    cold one, else (Kroger says cold, Grocy says pantry) the first cold
    location of the right kind (freezer for frozen). Never the pantry.
13. **Grocy's product → location map** is read at start, when the setting
    changes and every housekeeping pass while on (at most every 10 min).
14. **`switch.pantry_hub_unload`** (MQTT, command `pantry_hub/unload/set`,
    state `unload` in `pantry_hub/state`) behaves like **Start unloading**
    on the page: the station used last follows.
15. **"until today" fix**: `day()` treated every future date as today; future
    dates now read tomorrow / weekday / date.
16. **Best-by is optional and offered per scan, in the page only**: chips
    (1 week, 2 weeks, 1 month, 3 months, 1 year: today + 7/14/30/91/365
    days, the phone's local date) and a date field, under the last Unload
    scan and under the phone camera. The station has no screen, so a
    station scan gets its date from the page or not at all.
17. **What a chosen date changes**: that product's Grocy stock entries bought
    in the last 2 days (`purchased_date`; entries Grocy reports without one
    count too), via `PUT /stock/entry/{id}`, keeping amount, location, price
    and opened. Older stock is never touched. The date is remembered in
    memory for 24 hours for units booked later (Not tagging, Kroger
    auto-booking, a tag linked at the station, stock-take purchases); a
    restart forgets it. A link's own best-before still wins.
18. **No date and no product default = never expires (2999-12-31)**, not
    Grocy's fallback of today, which marked the whole 2026-12-01 order as
    expired. Products with default best-before days keep them.

## 0.4.7 + firmware 0.5.0: Scanner buttons

1. **Instructions are printed by Pantry Hub**, not by the firmware or a
   new HA script: the station publishes `.../print_instructions` with its
   current settings; Pantry Hub builds the sheet (`buttons.instructions`,
   the same texts as the page) and calls a Home Assistant print action.
   Pantry Hub already has an HA token, and the sheet stays in Python where
   it's tested. The action is a page setting (default
   `tiny_press.print_text`, which the current script uses), stored in
   Pantry Hub's DB. The HA script becomes a wrapper that publishes the same
   MQTT message (empty payload = the retained settings); its YAML is in the
   station README. **The live script isn't changed by this PR**: switch it
   after updating the app and the firmware, or the old fixed text stays.
2. **Send event to HA fires `esphome.kroger_scanner_button`**, not
   `kroger_scanner_button`: ESPHome devices can only fire events whose names
   start with `esphome.` (checked in ESPHome 2026.11's validator). Data:
   `gesture` (key) and `station`. Firing it from Pantry Hub instead would
   stop working whenever the app is down.
3. **Status check's "Kroger Restock's last call"** = the result of the last
   Kroger Restock action this device called (`scan_upc`, `print_list`,
   `sync`, `check_stock`), via ESPHome's `on_success` / `on_error` on
   `homeassistant.action` (needs HA 2025.10+). Kroger Restock has no
   status entity to read. Nothing called since boot counts as OK and the
   sensor says "not called since restart" (a test call would hit Kroger's
   API on every press).
4. **RFID reader detection**: the U107 driver now records whether the
   module ever answered and probes it 1.5 s after boot (one poll, then
   sleep). Link tags probes once more if it hasn't answered, then blinks
   red twice. Shown as the **RFID reader** sensor, in the published
   settings (`rfid`) and on the page ("not detected").
5. **Multi-press timing**: tap ≤ 0.5 s, next tap within 0.4 s, debounce
   25 ms; the fourth tap fires immediately. 0.4 s is what 0.4.x waited after
   a click, so a single press doesn't get slower; host tests cover presses
   of 60–350 ms with gaps of 80–350 ms for 1–4 taps. A tap followed by a
   hold counts only the hold; a fifth quick press starts a new gesture.
   Gestures are recognized in C++ (`link_mode::Buttons`, ticked every
   10 ms) instead of ESPHome's `on_multi_click`, which can't change its
   timings at run time (the hold times are settings).
6. **Thresholds**: short 1–5 s, long 2–15 s, 0.5 s steps; changing one moves
   the other to keep long ≥ short + 1 s (the firmware enforces it; the page
   refuses values that break it instead of moving them).
7. **Selects show labels, MQTT uses keys**: HA shows "Status check";
   MQTT and the page use `status`. Both parse on the device.
8. **The device is the only store**: the page sends changes to
   `.../buttons/set` and shows the station's retained `.../buttons`
   message (a change shows immediately on the page and is replaced by the
   station's message). No copy in Pantry Hub's DB, so nothing drifts.
9. **Try it runs the gesture's mapped action** (not the fixed single-press
   rule), on `.../buttons/run`.
10. **LED colours**: white = sent (print list, print instructions, sync,
    event); sync used to flash cyan, which now only means "left a mode".
11. **Sync Kroger cart now** = `kroger_restock.sync` then
    `kroger_restock.check_stock` (retry queued, then recheck out of stock).
12. **Old gestures go away**: there's no compatibility mode for the 0.4.x
    gestures; the defaults are new and the printed sheet lists them.

## 0.4.6: products without RFID tags (No tags)

1. **Stored in Pantry Hub's database, not Grocy userfields**: a
   `product_modes` table keyed by Grocy product id (only No-tags rows;
   no row = RFID tags). Userfields would need a Grocy schema change and
   a userfield read on every product lookup; the mode only matters to
   Pantry Hub. Uninstalling the app forgets the modes.
2. **Switching to No tags is one transaction**: links move to
   `link_history` (EPC, product, linked/unlinked times, reason `no_tags`),
   the allowance and conflicts are deleted, and adds still queued for its
   tags are cancelled (`resolution = cancelled`), so Grocy stock doesn't
   change. Departures of its old tags consume nothing.
3. **Switching back uses 0.4.4's Tag them**: no new mechanism. Its Grocy
   pantry stock appears under "In Grocy, not tagged"; Tag them turns it into
   an allowance (topped up), so the first arrivals of the new tags add
   nothing. Tags in `link_history` aren't relinked automatically.
4. **Linking is refused, not just ignored**: station scans of a No-tags
   barcode answer an error ("set to No tags … change it in Settings"),
   `relink`, counted sessions (Tag them, Tag N, Just bought) and a session
   already running all refuse. A conflict can therefore only come from a
   link made outside these paths (an old database, direct DB edits); it is
   still handled: the arrival isn't journaled, the tag is listed with
   Unlink, and the health line warns.
5. **Unload of a No-tags product books a purchase immediately** (amount 1,
   no price, Pantry location) and stores an already-closed unload row, so
   the Kroger "items to unload" countdown still counts it and Just bought
   doesn't list it.
6. **Kroger deliveries of a No-tags product are booked automatically**
   (Heather's review, Q1: no tag will ever confirm them). Their Grocy
   product is looked up (find only, never created) when a delivery arrives
   while any product is No tags, and when a product is switched; then a
   purchase with Kroger Restock's quantity and per-unit price, Pantry
   location, note "Kroger delivery <order> (No tags)". Switching a product
   to No tags books its open deliveries too.
   - **Shown for 24 h, then cleared**: "Added to Grocy (No tags)" with
     Undo. Undo is Grocy's transaction undo (the transaction id is stored
     with the row, so it survives a restart); undone rows disappear.
   - **Unload within 6 h of pickup**: pickup = the delivery's
     `received_at` (when Kroger Restock marked it received). Each scan is
     counted against the booked units (oldest delivery first), adds an
     unload row for that order (the prompt counts down) and books nothing;
     scans beyond the delivered quantity, or after 6 h, are purchases.
   - **Shorted / substituted**: Kroger Restock 0.18.0's `received` event
     carries no such flag; they come from `kroger_restock_order_update`
     (`order_number`, `shorted_item_ids` name → list item id, `substitutions`
     free text). Pantry Hub keeps them per order (meta
     `order_changes:<order>`). A shorted item is matched by item id; a
     substitution when its text contains the item's name (best effort,
     the text has no ids). Matched before booking: not booked, shown "Not
     added: shorted/substituted". Reported after booking: the purchase is
     undone automatically.
   - **"Never tag this product" in Not tagging** books that row as asked
     first, then switches the mode (which clears the allowance it made),
     so the row is never booked twice.
7. **Use refuses tagged products** ("uses RFID tags: the reader counts it
   when it leaves") instead of consuming: consuming would double count when
   the tag leaves. Unknown barcodes aren't created or added to "needs a
   product" in Use mode. Use never goes to the station (the firmware has no
   such mode); a web Use session leaves the station as it is.
8. **Manual actions only for No-tags products** and only at the Pantry
   location: + is a purchase (no price); − and Used up consume by amount
   with `location_id` (not spoiled); − / Used up refuse when the Pantry has
   none.
9. **Undo through Grocy's own transaction undo**
   (`POST /stock/transactions/{id}/undo`): add/consume return Grocy's
   `transaction_id`; Pantry Hub keeps an in-memory token for 10 s (the page
   offers it for 5 s), usable once. A restart forgets pending undos.
10. **Used-up No-tags products stay listed** (quantity 0) but only under the
    "No tags" filter, so + still works without cluttering "All".
11. **Stock-take counts them like any product** (inventory correction,
    Pantry only, review unchanged), never books an allowance and never
    offers Tag N; the scan toast says "(No tags)".
12. **`/api/state` → `tracking`**: counts per mode, `modes` (product id →
    "none"), No-tags rows with Pantry amount, and conflicts; pantry items
    carry `tracking`. No new MQTT entity: the planned HA API gets the field
    later.
13. **PRIVACY.md unchanged**: no new data path. The new tables hold Grocy
    product ids/names and tag EPCs, already listed, in the same local
    database; the manual actions use the same Grocy API.
14. **Schema 7** (add-only): `product_modes`, `link_history`,
    `tag_conflicts`; `received` gains `auto_state`, `auto_tid`, `auto_at`,
    `unload_matched`.

## 0.4.5: shutdown fix + continuous-mode warning

1. **Stopping flag + repeated cancel**: `Hub.stop()` sets `_stopping` (the
   tick and housekeeping loops check it each turn) and cancels every
   background loop again every 0.5 s until it has ended.
2. **10 s overall cap**: the shutdown runs as its own task; `stop()` waits
   at most `stop_timeout_s` (10 s) for it, then logs the step it was at and
   the tasks still running, and returns. Each step gives up at 80 % of the
   cap, so a loop that didn't end is named before `stop()` returns. The
   Grocy worker gets what's left of the budget for its in-flight call
   (it used to wait up to 20 s on its own).
3. **Root cause not pinned down**: the macOS dump showed the timer loop
   still ticking after its cancel, with nothing in Pantry Hub catching
   cancellation on that path; the fix doesn't depend on finding which call
   lost it.
4. **One-off CI proof**: a macOS job ran `test_just_bought.py` (and the new
   shutdown tests) 50× once for this PR, then was removed before merging.
5. **Continuous-mode warning**: shown whenever `reading_mode: continuous`
   (unless the door-needed warning already shows), worded for the no-door-
   sensor case; low priority, after the reader / Grocy / MQTT problems.
6. **Firmware 0.4.1**: the counted-session tap pause is a template number
   (1–4 s, step 0.5, restored after reboot, default 1.5 s); a rejected TX
   power steps up 1 dBm at a time to 26 dBm, the accepted value is logged
   once and kept for the session (not written back to the YAML).
7. **Hardware answers**: UDP source IP (Docker bridge) not needed in door
   mode; MQTT discovery entity IDs confirmed; UR4 announcements don't cross
   VLANs by design (static IP 192.168.99.202, no discovery fallback);
   connect-per-sweep stays the default. Recorded in the build report's
   hardware check table.

## 0.4.4: tag allowance + Pantry-only lowering

1. **Matched at the first arrival, not at linking.** The allowance is used
   when a *newly linked* tag first reaches the pantry (or at linking, if the
   tag is already there). Linking no longer marks a tag "already in stock"
   from booked units, so the station's message is plain "Linked to …".
   Explicit "already in stock" links (the mode card, the web checkbox) are
   unchanged and don't touch the allowance.
2. **"Newly tagged"** = a link whose first arrival hasn't been seen
   (new `links.fresh` column). Links from before 0.4.4 count as seen, so
   they never use an allowance; a relink is new again.
3. **Allowance table**: one row per booking (stock-take Apply: the counted
   units; Not tagging: the booked units; Grocy-only Tag them: Grocy's
   untagged units), each expiring 7 days after it was booked; the oldest is
   used first. Grocy-only **Tag them** tops the product's allowance up to the
   untagged count instead of adding, so pressing it twice doesn't double it.
   Tag N doesn't add more (the stock-take already did).
4. **Migration**: 0.4.3's `booked_credits` rows (remaining units and booking
   time, so the same expiry) move to `allowances` once, marked `migrated`;
   the old table is emptied.
5. **Where it's shown**: the product's Pantry row, a "Waiting for tags" list
   on the Tags page (the product may not be on the Pantry page yet) and a
   line per product in Details. Wording: "counted" for stock-take and
   Grocy-only units, "booked" for Not tagging.
6. **Lowering = consume from the Pantry** (`/stock/products/{id}/consume`,
   `location_id` = Pantry, `spoiled: false`, note "Pantry Hub stock-take").
   Raising stays an inventory correction (total + missing; Grocy puts the
   added units in the Pantry). The drop is the one the review showed
   (Grocy pantry − target); if the Pantry now holds less, only that is
   consumed and the row shows "Grocy still shows N in other locations"
   (other-location amount from the product's entries at Apply time). The
   note is also shown after a plain lowering when other locations hold
   stock.

## 0.4.3: Unload + Stock-take

1. **Long-press = hold 6 s.** "Hold 1–6 s" already syncs the Kroger cart, so
   Stock-take takes a hold of at least 6 s (fires while still held). Double-
   click now waits 0.4 s (was 0.2 s) after the second press so a triple-click
   isn't read as a double-click; a single click waits 0.4 s too.
2. **Single click** leaves Unload / Stock-take; in Kroger and link mode it
   still prints the list. The same gesture again (triple-click in Unload,
   6 s hold in Stock-take) also leaves.
3. **Colours**: Unload slow green; Stock-take slow amber (2.5 s pulse) —
   the in-stock session keeps its normal-speed amber in link mode, so the
   speed tells them apart.
4. **Station ↔ hub**: the station publishes `mode_state` on every change and
   `scan` for each barcode; the web UI sends `mode` to the station used last
   (else `kroger_scanner`). Both sides time out after 3 minutes; the station
   doesn't echo hub commands back.
5. **A scan's mode comes from the scanner** (station message / web call), so
   a scan arriving after the hub's session timed out still counts (and
   restarts the session).
6. **Unload rows**: one open row per barcode, +1 per scan (max 99), source
   `unload`, product resolved at scan time; Not tagging books without price,
   note "Pantry Hub: unloaded groceries".
7. **Unknown barcodes** go to the existing "needs a product" list (no row).
8. **Untracked items (Kroger Restock v0.17.3)**: event
   `kroger_restock_untracked_items` `{order_ref, untracked_count,
   pickup_window, received_at, config_entry_id}` (once per order at pickup,
   only when > 0) and, for a pickup while Pantry Hub was down,
   `untracked_orders` in `recent_received` (read at start and on every
   reconnect). An order is remembered once by `order_ref` (event and
   catch-up don't double it); the last 10 are kept. The prompt is for the
   newest order picked up in the last 6 hours and says **"about N"** (the
   count is a net difference); it disappears at 0, and further scans are
   still accepted. Unload scans in that window are tied to the order
   (`order_ref` on the unload row) and count down — except a product
   Kroger Restock tracked in the same order (a Just bought row with that
   `order_ref`, also when checked off by hand), which isn't untracked. The
   sensor `sensor.<store>_untracked_items_in_last_order` is found by its
   `order_ref` attribute in `GET /api/states` (never hard-coded) and adds
   "40 items in the order, 37 already in Just bought". Older Kroger Restock
   (no event, no `untracked_orders`): nothing shown, nothing logged.
9. **Unload / Stock-take work without Kroger Restock** (and without the HA
   API): only Grocy is needed; the Kroger lookup is skipped.
10. **Stock-take counts untagged units**; a product's target is counted +
    linked tags present. Products not counted appear in the review only if
    Grocy has pantry stock that the tags don't explain (all-tagged products
    that agree with Grocy are skipped, as asked).
11. **"Set" keeps other locations**: Grocy's inventory sets a product's total,
    so Pantry Hub sends `total − pantry + target`. (Grocy decides which entries
    a decrease removes; it may take from another location if the pantry has
    none of the right best-before dates.)
12. **"Add as purchases"** adds only positive differences (no price, note
    "Pantry Hub stock-take"); negative differences are reported, not
    consumed. "Gone" applies an inventory correction in either mode.
13. **Tag N only after Apply**, and the counted units are recorded as booked
    (the Not-tagging 7-day rule), so the first arrival of a tagged counted
    unit adds nothing. Known side effect: a *new* unit of the same product
    tagged within those 7 days is also matched (same as Not tagging).
14. **Grocy-only stock "Tag them"** links as already in stock (exact; no
    7-day credit needed). The list reads `GET /stock/locations/<id>/entries`,
    cached 60 s and refreshed in the background.
15. **ZXing 0.21.3** (`@zxing/library`, Apache-2.0, 336 KB) is bundled and
    loaded only when `BarcodeDetector` is missing; notice in
    `THIRD_PARTY_NOTICES.md`. Typed codes are never deduplicated; camera reads
    of the same code within 2.5 s are.
16. **One session at a time** (Unload or Stock-take, from any source); a new
    start replaces the old one. A stock-take's counts survive restarts (DB);
    the scanning session doesn't.
17. **Sidebar freshness (item 6)**: already fixed in 0.4.0; confirmed by a new
    browser test that loads the page in an iframe the way the HA sidebar
    does, removes and re-adds it, toggles visibility and goes back/forward.
    No code change was needed.

## 0.4.2: Kroger Restock contract fix

Checked against Kroger Restock v0.17.2 as installed (verified live on
Nov 27).

1. **`upc` key, code passed as is.** `lookup_product` gets `{"upc": <barcode
   as scanned / stored in Grocy>}`; Kroger Restock normalizes UPC-A, EAN-13,
   UPC-E and padding. `product_id` and `config_entry_id` aren't sent (one
   Kroger Restock entry assumed).
2. **Unknown `reason` values** (anything but not_found, plu_code,
   not_a_product_barcode, rate_limited, auth_failed) are treated as a failure
   worth retrying, not as "no picture".
3. **Rate limit**: no lookup for 1 h after `rate_limited`, from links and the
   backfill alike; a backfill stops at the first one ("Stopped: Kroger rate
   limit, try again in an hour"); a link-time fetch waits out the hour, then
   tries once more. Not remembered as "no picture".
4. **`auth_failed`** stops lookups until a person taps **Fetch missing
   pictures** (or the app restarts); it's shown in Details, in Settings →
   Product pictures and as a health issue ranked last but one (before dead
   antenna ports), so the banner shows it only when nothing more urgent is
   wrong.
5. **Barcode for Grocy** = `barcode` when sent, else `upc` with its check
   digit rebuilt (leading zeros stripped; ≤ 11 digits → UPC-A, 12 → EAN-13).
   Stored next to Kroger's `upc` and `product_id` (new `received.barcode`
   column; 0.4.1 rows are rebuilt on read).
6. **Matching order** before creating a product: the printed code, its
   UPC-A / EAN-13 twin, then Kroger's 13-digit form. UPC-E isn't expanded
   (Kroger Restock always sends the full code).
7. **0.4.1 duplicates aren't cleaned up automatically**: merging products is
   a Grocy decision (stock, history). A Just bought row from 0.4.1 that
   already points at a duplicate keeps it; the changelog says how to spot
   them.

## 0.4.1: Kroger Restock pictures + Just bought

Built against the Part A contract (`lookup_product`, `recent_received`, the
`kroger_restock_received` event) without the Kroger Restock code in hand.

1. **REST for actions, websocket for the event.** `lookup_product` /
   `recent_received` go through `POST /core/api/services/...?return_response`
   as specified; the REST base is derived from the websocket URL already in
   use (`ws://supervisor/core/websocket` → `http://supervisor/core/api`), so
   `PANTRY_HUB_HA_URL` covers development too. The event subscription is its
   own websocket connection (the door's connection only exists in door mode).
2. **"Is Kroger Restock there?"** = the action is listed by `GET /api/services`,
   cached 10 min, so installing it later is picked up without a restart.
3. **`recent_received` response shape.** Accepts `{"items": [...]}` or
   `{"received": [...]}`. *Confirmed in 0.4.2: v0.17.2 answers
   `{"days": N, "items": [...]}`.*
4. **Price is per unit.** Booked as Grocy's `price` (per stock unit).
   *Confirmed in 0.4.2.*
5. **Pictures only for barcode links.** A web relink by `#id` has no barcode,
   so no lookup. Backfill covers products Pantry Hub has linked or seen in
   Just bought, using the link's barcode or the product's first Grocy barcode.
6. **"Empty name"** also means a name equal to the barcode (what some
   lookups leave). Description is filled with "Brand · size" when empty.
7. **`pantryhub_` pictures are replaced only when Grocy lost the file**
   (backfill checks); otherwise "missing" means an empty `picture_file_name`.
8. **Not-found memory** (30 days) applies to the backfill; a fresh link still
   asks once (the person is holding the product now).
9. **Retries**: link-time picture fetch retries after 10 s, 60 s, 5 min for
   network / Home Assistant / Grocy / 5xx-429 image errors; a bad image (too
   big, not an image, 4xx) is not retried. Logs name the image host only.
10. **Resize** with Pillow 13.0.0 (musllinux wheels for amd64 and aarch64;
    adds about 5 MB to the image). Transparent PNGs are flattened on white.
11. **Picture route renamed** to `/api/picture/<id>` with
    `private, max-age=86400`; the page appends `?v=<n>`, bumped when Pantry Hub
    sets that product's picture, so a new picture shows at once. A "no
    picture" answer stays `no-store` / 204 and is re-checked server-side
    every 5 min.
12. **Station for Tag them** is the station that last sent a barcode or tag,
    else `kroger_scanner`. No station picker (one station today).
13. **One tag per tap** is enforced by the firmware (one scan per result,
    1.5 s pause), plus the hub's existing 1 s strongest-RSSI window.
14. **Skipped tags**: a tag already linked to *this* product is skipped and
    not counted; a tag linked to *another* product is skipped too (relink it
    in the web UI), with status `tag_already_linked` either way so old
    firmware shows magenta.
15. **Counted-session timeout** counts from the start or the last tap
    (60 s); "Tag them" again continues with the units left.
16. **No double count** = a "booked credit" per Not-tagging booking, used by
    the next links of that product within 7 days (station, counted session
    or web relink) as "already in stock". The credit is recorded only after
    Grocy accepted the purchase; a refused purchase reopens the row.
17. **Event log** for a matched unit: an entry `matched_booked` in the recent
    events of `/api/state` plus an info log line (the UI has no event list).
18. **Product created from a delivery** uses Grocy's first quantity unit for
    every unit field and the pantry location; the picture follows through
    the normal picture flow.
19. **Older rows** (14–30 days) are listed under a collapsed "Older" and not
    counted in "N items to tag"; rows are deleted 30 days after
    `received_at` (or arrival, if that's in the future/unparsable).
20. **Quantity capped at 99** per delivery row (guards a bad payload).
21. **Firmware 0.3.0**: `on_json_message` on `.../start`; counted state
    lives in `link_mode.h` (host-tested) like the in-stock session.

## 0.4.0: UI redesign + stale-page fix

1. **Part 1 is server-side only.** Commit 1 adds `no-store` and `GET /api/state`; the page's polling arrives with the new shell (commit 2), because the old server-rendered page was replaced in the same release. Reverting commit 2 alone leaves a working API with the old page.
2. **`tokens.css` created here, not copied.** Laundry Hub v0.2 isn't merged (its `main` is v0.1.2 and its open branch has no `frontend/tokens.css`), so the shared tokens were written from the agreed values. The file says the two copies must stay in sync; whichever lands second must match.
3. **Inter isn't downloaded.** `font-family: Inter, system-ui, …` uses Inter only where it's installed; loading Google Fonts from an ingress page would add a third-party request and break offline. To bundle it: add `inter.woff2` to `static/` with an `@font-face` rule.
4. **App palette in `app.css`.** `--ph-*` (Harvest & Clay) lives in Pantry Hub's own stylesheet; `tokens.css` holds only what Laundry Hub shares.
5. **Dark mode values.** Same hues, accents ~15% lighter (accent `#C96D37`, sage `#7C9A6B`), surfaces `#1B1814` / cards `#26221E`, picked to keep 4.5:1 text contrast.
6. **Product pictures via the app.** `GET /api/product-picture/{id}` fetches Grocy's thumbnail (`best_fit` 128 px), caches it 1 h per product in memory, and answers **204** (not 404) when there's none, so the browser logs no console error and the page shows the neutral icon.
7. **No brand/size line.** The mockup's "Hunt's · 14.5 oz" isn't data Pantry Hub has; the row shows "since Tue" (the earliest arrival of that product's tags in the current cycle).
8. **Health priority.** Antenna settings error → reader offline → reader not answered yet → Grocy unreachable → failed Grocy updates → MQTT disconnected → no / missing door sensor → dead antenna port. The banner shows the first; Details lists all.
9. **No "Grocy not set up yet" banner.** The app refuses to start without working Grocy credentials, so it can't be shown; "Can't reach Grocy" covers outages. Added "Connecting to the reader…" for the time before the reader first answers.
10. **Door check logic.** Needs a change from the starting raw state (door closed → opened) held for 3 s, then compares the interpreted state: open → "Looks right ✓", closed → "This sensor reports the opposite. Flip it?". 60 s without a change, or a sensor not reporting on/off at the start → "Didn't see the door change". Flip writes the same `door_inverted` value as 0.3.x.
11. **Picking a sensor saves immediately.** Tapping an option saves it (no separate Save button), like a native picker.
12. **Kept features not on the mockups.** Barcodes needing a Grocy product (Tags), the resync report and "Compare with Grocy" (Settings → Grocy), and linking an unlinked tag by barcode / `#id` (inside "How to link") all existed before; dropping them would remove actions.
13. **Actions answer JSON on the same paths.** `{ok, message}`; CSRF as form field `csrf` or header `X-CSRF-Token`; a stale token is 403 JSON. New `POST /settings/inverted`; `POST /settings/door` still accepts `inverted`.
14. **`/settings/door-state` → `/api/door`.** Only the old page used it.
15. **Cache busting for JS modules.** Modules import `./x.js?v=__VERSION__`; the server substitutes the version when serving, so an upgrade never mixes cached old modules with new ones.
16. **Slot re-rendering.** Each screen is split into slots re-rendered only when their HTML changes; a slot is skipped while the cursor is in one of its fields, and typed values are kept, so a 3 s poll never closes the keyboard.
17. **Browser tests.** Python Playwright 1.63.0 (matches the preinstalled Chromium build) in a new `ui` extra; `tests/test_ui_browser.py` is skipped where it isn't installed and runs in a new "UI smoke" CI job that uploads screenshots.
18. **Freshness label.** "Updated N s ago" counts from the browser's last successful fetch, so a phone with a wrong clock still shows the truth.
19. **Version in the footer of every tab**, not in the title.
20. **Recent events in `/api/state` only.** The last 20 arrivals/departures are in the API (in memory, cleared on restart) but not shown; the mockups have no place for them.
21. **Hash routing** (`#/pantry`, `#/tags`, `#/settings`) works inside the ingress iframe and survives a reload.
22. **"Check now" hidden in continuous mode**, where there are no sweeps.
