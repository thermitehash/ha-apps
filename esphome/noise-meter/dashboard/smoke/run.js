// Smoke test: renders the noise hourly card (14 days, empty, no limit
// entities) at 390x844 in light and dark, fails on page errors, horizontal
// overflow, wrong bar counts or colours, or an accepted bad config, and
// writes screenshots to ../screenshots/.
// Usage: cd esphome/noise-meter/dashboard/smoke && node run.js
const path = require("path");
const { chromium } = require("playwright");
const out = process.env.OUT || path.join(__dirname, "..", "screenshots");
(async () => {
  const b = await chromium.launch();
  let failed = false;
  for (const theme of ["light", "dark"]) {
    const p = await b.newPage({ viewport: { width: 390, height: 844 }, deviceScaleFactor: 2, timezoneId: "America/Chicago" });
    const errs = [];
    p.on("pageerror", (e) => errs.push(e.message));
    p.on("console", (m) => m.type() === "error" && errs.push(m.text()));
    await p.goto("file://" + path.join(__dirname, "harness.html") + "?theme=" + theme);
    await p.waitForTimeout(400);
    // Tap one bar to check the readout.
    const box = await p.evaluate(() => { const r = document.getElementById("full").shadowRoot.querySelector("svg").getBoundingClientRect(); return { x: r.x, y: r.y, w: r.width, h: r.height }; });
    await p.mouse.click(box.x + box.w * 0.6, box.y + box.h / 2);
    await p.waitForTimeout(100);
    await p.screenshot({ path: path.join(out, `noise-hourly-390-${theme}.png`), fullPage: true });
    const r = await p.evaluate(() => {
      const sr = (id) => document.getElementById(id).shadowRoot;
      const fills = [...sr("full").querySelectorAll("rect.bar")].map((e) => e.getAttribute("fill"));
      return {
        sw: document.documentElement.scrollWidth, rows: window.__rows, bars: fills.length,
        red: fills.filter((f) => f === "#e53935").length, amber: fills.filter((f) => f === "#fb8c00").length,
        limits: sr("full").querySelectorAll("line.lim").length, note: sr("full").querySelector(".note").textContent,
        empty: sr("empty").querySelectorAll("text.empty").length, nolimBars: sr("nolim").querySelectorAll("rect.bar").length,
        nolimRed: [...sr("nolim").querySelectorAll("rect.bar")].filter((e) => e.getAttribute("fill") !== "#43a047").length,
        bad: window.__bad, call: window.__calls[0],
      };
    });
    const ok = !errs.length && r.sw <= 390 && r.bars === r.rows && r.red > 0 && r.amber > 0 && r.limits === 2 &&
      /loudest \d+ dB/.test(r.note) && r.empty === 1 && r.nolimBars > 0 && r.nolimRed === 0 && r.bad === false &&
      r.call.period === "hour" && r.call.types[0] === "max";
    failed ||= !ok;
    console.log(`${theme}: ${ok ? "OK" : "FAIL"}`, errs, JSON.stringify({ ...r, call: undefined }));
    await p.close();
  }
  await b.close();
  process.exit(failed ? 1 : 0);
})();
