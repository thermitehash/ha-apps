// Smoke test: renders the card with sample data at 390x844 in light and dark,
// stacked and tabs layouts, fails on any page error or horizontal overflow,
// checks x/y placement, and writes screenshots to ../screenshots/.
// Usage: cd dashboards/floor-plan/smoke && npm i --no-save @mdi/js@7 && node run.js
const fs = require("fs");
const path = require("path");
const { chromium } = require("playwright");
const mdi = require("@mdi/js");
const names = ["cellphone", "briefcase", "watch-variant", "tablet", "car", "trash-can-outline", "recycle", "tag", "map-marker"];
const camel = (n) => "mdi" + n.split("-").map((w) => w[0].toUpperCase() + w.slice(1)).join("");
const icons = Object.fromEntries(names.map((n) => ["mdi:" + n, mdi[camel(n)]]));
const page = path.join(__dirname, "harness.html");
// CARD_JSON=<file> renders your own card config (e.g. a private floor plan); OUT=<dir> moves the screenshots.
let html = fs.readFileSync(path.join(__dirname, "harness.template.html"), "utf8").replace("__ICONS__", JSON.stringify(icons));
if (process.env.CARD_JSON) html = html.replace("<script src=", `<script>window.CARD_CONFIG=${fs.readFileSync(process.env.CARD_JSON, "utf8")}</script><script src=`);
fs.writeFileSync(page, html);
const out = process.env.OUT || path.join(__dirname, "..", "screenshots");
(async () => {
  const b = await chromium.launch();
  let failed = false;
  for (const [theme, layout, full] of [["light", "stacked", true], ["dark", "stacked", true], ["light", "tabs", false], ["dark", "tabs", false]]) {
    const p = await b.newPage({ viewport: { width: 390, height: 844 }, deviceScaleFactor: 2 });
    const errs = [];
    p.on("pageerror", (e) => errs.push(e.message));
    p.on("console", (m) => m.type() === "error" && errs.push(m.text()));
    await p.goto("file://" + page + "?theme=" + theme + "&cfg=" + encodeURIComponent(JSON.stringify({ layout })));
    await p.waitForTimeout(400);
    await p.screenshot({ path: path.join(out, `${layout}-390-${theme}.png`), fullPage: full });
    const sw = await p.evaluate(() => document.documentElement.scrollWidth);
    const ok = !errs.length && sw <= 390;
    failed ||= !ok;
    console.log(`${layout} ${theme}: ${ok ? "OK" : "FAIL"}`, errs, `scrollWidth=${sw}`);
    await p.close();
  }
  const p = await b.newPage({ viewport: { width: 390, height: 844 } });
  await p.goto("file://" + page + "?xy=1");
  await p.waitForTimeout(300);
  const style = await p.evaluate(() => {
    const m = document.querySelector("woodbine-floor-plan-card").shadowRoot.querySelector('.marker[data-entity="sensor.trash_can_area"]');
    return m ? m.getAttribute("style") : null;
  });
  // example house: view x -1.5..41.5, y -7.5..29.5, so (3, 6) is 10.465% / 63.514%
  // owner + colour from the Phone Pairing owner label, borrowed from the linked Private BLE
  // device (the watch's Bermuda device has no labels and no owner in its name)
  const ownerOk = await p.evaluate(() => {
    const m = document.querySelector("woodbine-floor-plan-card").shadowRoot.querySelector('.marker[data-entity="sensor.alex_watch_area"]');
    return !!m && m.getAttribute("style").includes("--c:var(--purple-color, purple)");
  });
  failed ||= !ownerOk;
  console.log(`owner label colour (linked device): ${ownerOk ? "OK" : "FAIL"}`);
  // "still" ring: 95 min in one room, distance swing 1.5 ft -> ring;
  // 40 min in one room but distance swung 11 ft -> moving, no ring; 3 min -> no ring
  const stillOk = await p.evaluate(() => {
    const r = document.querySelector("woodbine-floor-plan-card").shadowRoot;
    const has = (id) => r.querySelector(`.marker[data-entity="${id}"]`).classList.contains("still");
    return has("sensor.kid_ipad_area") && !has("sensor.alex_work_phone_area") && !has("sensor.alex_watch_area");
  });
  failed ||= !stillOk;
  console.log(`still ring: ${stillOk ? "OK" : "FAIL"}`);
  // stack: Alex's phone + watch in one room -> one marker, count 2, moving watch on top
  const stackOk = await p.evaluate(() => {
    const r = document.querySelector("woodbine-floor-plan-card").shadowRoot;
    const m = r.querySelector('.marker[data-entity="sensor.alex_watch_area"]');
    return !!m && m.classList.contains("stack") && m.querySelector(".n").textContent === "2" &&
      !r.querySelector('.marker[data-entity="sensor.alex_iphone_area"]');
  });
  failed ||= !stackOk;
  console.log(`stack (count, watch on top): ${stackOk ? "OK" : "FAIL"}`);
  // tap a stack: it fans out; tap a fanned device: its info opens and the fan stays;
  // tap anywhere else: it restacks
  const card = "woodbine-floor-plan-card";
  await p.evaluate(() => { window.__info = []; document.addEventListener("hass-more-info", (e) => window.__info.push(e.detail.entityId)); });
  await p.locator(`${card} .marker.stack`).first().click();
  await p.waitForTimeout(300);
  const fanCount = await p.locator(`${card} .marker.fan`).count();
  await p.screenshot({ path: path.join(out, "stack-open-390-light.png"), clip: { x: 0, y: 0, width: 390, height: 520 } });
  await p.locator(`${card} .marker.fan[data-entity="sensor.alex_iphone_area"]`).click();
  const info = await p.evaluate(() => window.__info.slice());
  const stillOpen = await p.locator(`${card} .marker.fan`).count();
  await p.mouse.click(5, 5);
  await p.waitForTimeout(100);
  const closed = await p.locator(`${card} .marker.fan`).count();
  const fanOk = fanCount === 2 && info.join() === "sensor.alex_iphone_area" && stillOpen === 2 && closed === 0;
  failed ||= !fanOk;
  console.log(`stack opens/info/restacks: ${fanOk ? "OK" : "FAIL"}`, { fanCount, info, stillOpen, closed });
  // settle: a device flipping Living Room <-> Office, mostly Living Room, shows in Living Room
  const settleOk = await p.evaluate(() => {
    const m = document.querySelector("woodbine-floor-plan-card").shadowRoot.querySelector('.marker[data-entity="sensor.flap_ipad_area"]');
    return !!m && m.getAttribute("title").split("\n")[0].endsWith("Living Room");
  });
  failed ||= !settleOk;
  console.log(`settle (no flicker): ${settleOk ? "OK" : "FAIL"}`);
  // hover text + list: distance from the nearest room sensor, signal, last heard
  const detail = await p.evaluate(() => {
    const r = document.querySelector("woodbine-floor-plan-card").shadowRoot;
    const m = r.querySelector('.marker[data-entity="sensor.kid_ipad_area"]');
    const row = r.querySelector('.row[data-entity="sensor.kid_ipad_area"] .detail');
    return { title: m && m.getAttribute("title"), row: row ? row.textContent : null };
  });
  const want = "13 ft from Hall proxy · -71 dBm (fair)";
  const detailOk = !!detail.title && detail.title.includes(want) && /heard (just now|\d+ min ago)/.test(detail.title) &&
    /in this room for \d+ h/.test(detail.title) && (detail.row === null || detail.row.startsWith(want));
  failed ||= !detailOk;
  console.log(`signal details: ${detailOk ? "OK" : "FAIL"}`, detail);
  // long press a room: go to the view with its area card (or the card's own tap target);
  // a room without an area card says so; a short tap does neither
  const nav = await p.evaluate(() => {
    window.__nav = []; window.__toast = [];
    history.pushState = (s, t, url) => window.__nav.push(url);
    document.addEventListener("hass-notification", (e) => window.__toast.push(e.detail.message));
    const r = document.querySelector("woodbine-floor-plan-card").shadowRoot.querySelectorAll(".plan")[1].getBoundingClientRect();
    const at = (x, y) => [r.left + ((x + 1.5) / 43) * r.width, r.top + ((29.5 - y) / 37) * r.height];
    return { kitchen: at(9, 26), office: at(32, 3), entry: at(21, 14), living: at(4, 2) };
  });
  const press = async ([x, y], ms) => { await p.mouse.move(x, y); await p.mouse.down(); await p.waitForTimeout(ms); await p.mouse.up(); await p.waitForTimeout(150); };
  await press(nav.kitchen, 120);
  const afterTap = await p.evaluate(() => window.__nav.length);
  await press(nav.kitchen, 700);
  await press(nav.office, 700);
  await press(nav.entry, 700);
  const got = await p.evaluate(() => ({ nav: window.__nav, toast: window.__toast, info: window.__info.length }));
  const holdOk = afterTap === 0 && got.info === 1 && got.nav.join() === "/home/downstairs,/home/office" && got.toast.join() === "Entry has no area card";
  failed ||= !holdOk;
  console.log(`long press -> area card: ${holdOk ? "OK" : "FAIL"}`, got);
  const xyOk = process.env.CARD_JSON ? !!style : !!style && style.includes("left:10.465%") && style.includes("top:63.514%");
  failed ||= !xyOk;
  console.log(`x/y placement: ${xyOk ? "OK" : "FAIL"} ${style}`);
  await b.close();
  fs.unlinkSync(page);
  process.exit(failed ? 1 : 0);
})();
