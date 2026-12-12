// Smoke test: renders the cough graph card with sample sessions (long night
// with a pause, just started, finished, empty) at 390x844 in light and dark,
// fails on any page error, horizontal overflow, missing bars or an accepted
// bad config, and writes screenshots to ../screenshots/.
// Usage: cd cough-tracker/dashboards/smoke && node run.js
const path = require("path");
const { chromium } = require("playwright");
const page = path.join(__dirname, "harness.html");
const out = process.env.OUT || path.join(__dirname, "..", "screenshots");
(async () => {
  const b = await chromium.launch();
  let failed = false;
  for (const theme of ["light", "dark"]) {
    const p = await b.newPage({ viewport: { width: 390, height: 844 }, deviceScaleFactor: 2, timezoneId: "America/Chicago" });
    const errs = [];
    p.on("pageerror", (e) => errs.push(e.message));
    p.on("console", (m) => m.type() === "error" && errs.push(m.text()));
    await p.goto("file://" + page + "?theme=" + theme);
    await p.waitForTimeout(400);
    await p.screenshot({ path: path.join(out, `cough-graph-390-${theme}.png`), fullPage: true });
    const r = await p.evaluate(() => {
      const q = (id, sel) => document.getElementById(id).shadowRoot.querySelectorAll(sel).length;
      return {
        sw: document.documentElement.scrollWidth,
        longBars: q("long", "rect.bar"), longGaps: q("long", "rect.gap"), longNow: q("long", "line.now"),
        shortBars: q("short", "rect.bar"), idleNow: q("idle", "line.now"), empty: q("empty", "text.empty"),
        bad: window.__badConfigAccepted,
      };
    });
    const ok = !errs.length && r.sw <= 390 && r.longBars === 10 && r.longGaps === 1 && r.longNow === 1 &&
      r.shortBars === 1 && r.idleNow === 0 && r.empty === 1 && !r.bad;
    failed ||= !ok;
    console.log(`${theme}: ${ok ? "OK" : "FAIL"}`, errs, JSON.stringify(r));
    await p.close();
  }
  // Card picker entry and editor (room dropdown), loaded twice like an
  // upgrade from a hand-added copy.
  for (const theme of ["light", "dark"]) {
    const p = await b.newPage({ viewport: { width: 390, height: 844 }, deviceScaleFactor: 2, timezoneId: "America/Chicago" });
    const errs = [];
    p.on("pageerror", (e) => errs.push(e.message));
    p.on("console", (m) => m.type() === "error" && errs.push(m.text()));
    await p.goto("file://" + path.join(__dirname, "editor.html") + "?theme=" + theme);
    await p.waitForTimeout(300);
    const before = await p.evaluate(() => {
      const root = document.querySelector("cough-graph-card-editor").shadowRoot;
      return { cards: window.__cards, stub: window.__stub, rooms: [...root.querySelectorAll("#room option")].map((o) => o.textContent) };
    });
    await p.evaluate(() => {
      const s = document.querySelector("cough-graph-card-editor").shadowRoot.getElementById("room");
      s.value = "sensor.cough_tracker_playroom_coughs"; s.dispatchEvent(new Event("change"));
    });
    await p.waitForTimeout(200);
    await p.screenshot({ path: path.join(out, `cough-graph-editor-390-${theme}.png`), fullPage: true });
    const r = await p.evaluate(() => ({ sw: document.documentElement.scrollWidth, events: window.__events }));
    const ok = !errs.length && r.sw <= 390 && before.cards === 1 && before.stub === "sensor.cough_tracker_nursery_coughs" &&
      before.rooms.join() === "Nursery,Playroom" && r.events.length === 1 && r.events[0].entity === "sensor.cough_tracker_playroom_coughs";
    failed ||= !ok;
    console.log(`editor ${theme}: ${ok ? "OK" : "FAIL"}`, errs, JSON.stringify({ ...before, ...r }));
    await p.close();
  }
  await b.close();
  process.exit(failed ? 1 : 0);
})();
