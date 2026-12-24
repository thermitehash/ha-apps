// Smoke test: renders the noise hourly card (14 days, empty, no limit
// entities) at 390x844 in light and dark, fails on page errors, horizontal
// overflow, wrong bar counts or colours, or an accepted bad config, and
// writes screenshots to ../screenshots/. Checks the 5-minute backfill too. Also checks the live gauge: above
// the chart at 390 px, beside it at 1024 px, bands and needle drawn.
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
    const box = await p.evaluate(() => { const e = document.getElementById("full").shadowRoot.querySelector(".scroll"); e.scrollIntoView({ block: "center" }); const r = e.getBoundingClientRect(); return { x: r.x, y: r.y, w: r.width, h: r.height }; });
    await p.mouse.click(box.x + box.w * 0.6, box.y + box.h / 2);
    await p.waitForTimeout(100);
    await p.screenshot({ path: path.join(out, `noise-hourly-390-${theme}.png`), fullPage: true });
    const gaugeCheck = async () => p.evaluate(() => {
      const sr = document.getElementById("gauge").shadowRoot;
      const g = sr.querySelector(".gauge").getBoundingClientRect(), m = sr.querySelector(".main").getBoundingClientRect();
      return { arcs: sr.querySelectorAll(".gauge path").length, needle: sr.querySelectorAll(".gauge line.needle").length,
        state: sr.querySelector(".gauge .state").textContent, val: sr.querySelector(".gauge .val").textContent,
        above: g.bottom <= m.top + 1, beside: g.right <= m.left + 1 && g.top < m.bottom, hiddenElsewhere: !!document.getElementById("full").shadowRoot.querySelector(".gauge[hidden]") };
    });
    const g390 = await gaugeCheck();
    await p.setViewportSize({ width: 1024, height: 844 });
    await p.waitForTimeout(300);
    const g1024 = await gaugeCheck();
    await p.screenshot({ path: path.join(out, `noise-gauge-1024-${theme}.png`), clip: { x: 0, y: 0, width: 1024, height: 360 } });
    await p.setViewportSize({ width: 390, height: 844 });
    await p.waitForTimeout(300);
    const gOk = g390.arcs === 3 && g390.needle === 1 && g390.state === "Too loud" && /^72/.test(g390.val) && g390.above && g1024.beside && g390.hiddenElsewhere;
    if (!gOk) console.log("gauge FAIL", JSON.stringify({ g390, g1024 }));
    const r = await p.evaluate(() => {
      const sr = (id) => document.getElementById(id).shadowRoot;
      const fills = [...sr("full").querySelectorAll("rect.bar")].map((e) => e.getAttribute("fill"));
      return {
        sw: document.documentElement.scrollWidth, rows: window.__rows, bars: fills.length,
        red: fills.filter((f) => f === "#e53935").length, amber: fills.filter((f) => f === "#fb8c00").length,
        limits: sr("full").querySelectorAll("line.lim").length, note: sr("full").querySelector(".note").textContent,
        empty: sr("empty").querySelectorAll("text.empty").length, nolimBars: sr("nolim").querySelectorAll("rect.bar").length,
        nolimRed: [...sr("nolim").querySelectorAll("rect.bar")].filter((e) => e.getAttribute("fill") !== "#43a047").length,
        nolimSum: sr("nolim").querySelector(".sum").textContent, nolimCall: window.__calls.find((c) => /peak/.test(c.statistic_ids[0])),
        bad: window.__bad, call: window.__calls[0],
        scroll: (() => { const e = sr("full").querySelector(".scroll"); return { sw: e.scrollWidth, cw: e.clientWidth, right: e.scrollLeft + e.clientWidth >= e.scrollWidth - 2 }; })(),
        fullBarW: +sr("full").querySelector("rect.bar").getAttribute("width"),
        freshBars: [...sr("fresh").querySelectorAll("rect.bar")].map((e) => [+e.getAttribute("x"), +e.getAttribute("width")]),
        freshSum: sr("fresh").querySelector(".sum").textContent,
        tvMarks: [...sr("tv").querySelectorAll("rect.tv")].length, tvSum: sr("tv").querySelector(".sum").textContent,
        tvLegend: sr("tv").querySelector(".legend").textContent, fullMarks: sr("full").querySelectorAll("rect.tv").length,
        tvTop: Math.min(...[...sr("tv").querySelectorAll("rect.bar")].map((e) => +e.getAttribute("y"))),
        L: window.__L, histCall: window.__calls.find((c) => c.type === "history/history_during_period"),
        backBars: sr("backfill").querySelectorAll("rect.bar").length, backSum: sr("backfill").querySelector(".sum").textContent,
        fillCall: window.__calls.find((c) => c.period === "5minute" && new Date(c.end_time).getTime() === window.__L + 3600000),
      };
    });
    const ok = !errs.length && r.sw <= 390 && r.bars === r.rows && r.red > 0 && r.amber > 0 && r.limits === 2 &&
      /loudest 5-minute average \d+ dB/.test(r.note) && r.empty === 1 && r.nolimBars > 0 && r.nolimRed === 0 && r.bad === false &&
      r.call.period === "hour" && r.call.types[0] === "max" && gOk &&
      r.scroll.sw > r.scroll.cw && r.scroll.right && r.fullBarW >= 6 &&
      /split second/.test(r.nolimSum) && !!r.nolimCall && r.call.statistic_ids[0].endsWith("_sound_level_5_min") &&
      r.freshBars.length === 2 && r.freshBars[0][0] < 10 && r.freshBars[0][1] >= 20 &&
      /^Each bar is the hour's loudest 5-minute average\. Loudest: 96 dB on .+\. 2 hours measured: 1 too loud, 1 getting loud, 0 calm\.$/.test(r.freshSum) &&
      r.backBars === 2 && /Loudest: 85 dB on .+\. 2 hours measured: 2 too loud, 0 getting loud, 0 calm\.$/.test(r.backSum) &&
      !!r.fillCall && r.fillCall.statistic_ids[0] === "sensor.noise_meter_great_room_sound_level" && r.fillCall.types[0] === "mean" &&
      r.tvMarks === 5 && /TV on in 5 of them\.$/.test(r.tvSum) && /TV on/.test(r.tvLegend) && r.fullMarks === 0 &&
      r.tvTop >= 24 && !!r.histCall && r.histCall.entity_ids[0] === "media_player.great_room_tv" &&
      new Date(r.histCall.end_time).getTime() === r.L;
    failed ||= !ok;
    console.log(`${theme}: ${ok ? "OK" : "FAIL"}`, errs, JSON.stringify({ ...r, call: undefined }));
    await p.close();
  }
  await b.close();
  process.exit(failed ? 1 : 0);
})();
