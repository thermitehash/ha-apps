// Smoke test for the setup page: 390x844 in light and dark. Fails on page
// errors, horizontal overflow, any typed entity field (every camera and
// entity must be a dropdown), a leaked stream URL, a wrong live check, or a
// save that doesn't write the picked condition. Screenshots go to ../screenshots/.
// Usage: cd cough-tracker/setup-smoke && node run.js   (python with the app installed on PATH)
const { spawn } = require("child_process");
const fs = require("fs");
const os = require("os");
const path = require("path");
const { chromium } = require("playwright");

const PORT = 18099;
const out = path.join(os.tmpdir(), `cough-setup-saved-${process.pid}.json`);
const shots = process.env.OUT || path.join(__dirname, "..", "screenshots");
fs.mkdirSync(shots, { recursive: true });

(async () => {
  const server = spawn(process.env.PYTHON || "python3", [path.join(__dirname, "serve.py"), String(PORT), out], { stdio: ["ignore", "pipe", "inherit"] });
  await new Promise((ok, bad) => { server.stdout.on("data", (d) => String(d).includes("ready") && ok()); server.on("exit", (c) => bad(new Error(`server exited ${c}`))); });
  const b = await chromium.launch();
  let failed = false;
  try {
    for (const theme of ["light", "dark"]) {
      const p = await b.newPage({ viewport: { width: 390, height: 844 }, deviceScaleFactor: 2, colorScheme: theme });
      const errs = [];
      p.on("pageerror", (e) => errs.push(e.message));
      p.on("console", (m) => m.type() === "error" && errs.push(m.text()));
      await p.goto(`http://127.0.0.1:${PORT}/`);
      await p.waitForSelector(".verdict.bad");
      await p.waitForTimeout(400);
      await p.screenshot({ path: path.join(shots, `setup-390-${theme}.png`), fullPage: true });
      const r = await p.evaluate(() => {
        const html = document.documentElement.outerHTML;
        const typedEntity = [...document.querySelectorAll("input[type=text]")].filter((i) => /\w+\.\w+/.test(i.value) && !i.ariaLabel?.startsWith("Room"));
        return {
          sw: document.documentElement.scrollWidth,
          rooms: document.querySelectorAll("[data-room]").length,
          entitySelects: document.querySelectorAll('select[aria-label="Entity"]').length,
          cameraSelects: document.querySelectorAll('select[aria-label="Camera"]').length,
          micSelects: document.querySelectorAll('select[aria-label="Microphone"]').length,
          micName: document.querySelector('select[aria-label="Microphone"]')?.selectedOptions[0]?.textContent,
          keepNow: document.querySelector('[data-room="0"] [data-cond="k0"]').textContent,
          typedEntity: typedEntity.length,
          leak: html.includes("192.0.2.10"),
          verdict: document.querySelector('[data-verdict="0"]').textContent,
          doorNow: document.querySelector('[data-room="0"] [data-cond="g0"]').textContent,
          roomSelects: document.querySelectorAll('select[aria-label="Room"]').length,
          roomPicked: [...document.querySelectorAll('select[aria-label="Room"]')].map((s) => s.value).join(","),
          locked: [...document.querySelectorAll("[data-room] fieldset")].map((f) => f.disabled).join(","),
          // The Nursery's camera list is filtered to the Nursery (2 cameras + "Choose").
          nurseryCams: document.querySelector('[data-room="0"] select[aria-label="Camera"]').options.length,
          // The Playroom's hall-motion condition is in another area, so its list shows every room.
          hallAll: document.querySelector('[data-room="2"] select[aria-label="Entity"]').options.length > 3,
        };
      });
      const ok = !errs.length && r.sw <= 390 && r.rooms === 3 && r.entitySelects === 6 && r.cameraSelects === 1 && r.micSelects === 1 &&
        r.micName === "Playroom Mic" && r.keepNow.includes("Closed") &&
        r.typedEntity === 0 && !r.leak && r.verdict.includes("Nursery sound machine") && r.doorNow.includes("Closed") &&
        r.roomSelects === 3 && r.roomPicked === "nursery,,playroom" && r.locked === "false,true,false" && r.nurseryCams === 3 && r.hallAll;
      failed ||= !ok;
      console.log(`${theme}: ${ok ? "OK" : "FAIL"}`, errs, JSON.stringify(r));
      await p.close();
    }
    // Pick a state from the dropdown, add a condition from the dropdown, save.
    const p = await b.newPage({ viewport: { width: 390, height: 844 } });
    await p.goto(`http://127.0.0.1:${PORT}/`);
    await p.waitForSelector(".verdict");
    const room = p.locator('[data-room="0"]');
    await room.locator('select[aria-label="State"]').nth(2).selectOption("idle");
    await p.waitForSelector('[data-verdict="0"].ok');
    await room.getByText("+ Add a condition").first().click();
    await room.locator('input[type=search]').nth(4).fill("lamp");
    await room.locator('select[aria-label="Entity"]').nth(3).selectOption("light.nursery_lamp");
    await room.locator('select[aria-label="State"]').nth(3).selectOption("off");
    // The Den's microphone isn't in the Playroom: it's listed after "Show all rooms".
    const playMic = p.locator('[data-room="2"] select[aria-label="Microphone"]');
    const filtered = (await playMic.locator("option").count()) === 2;
    await p.locator('[data-room="2"]').getByText("Show all rooms").first().click();
    await playMic.selectOption("switch.den_voice_cough_tracker_stream");
    // Saving is refused until every room card has its room.
    await p.getByText("Save and restart").click();
    await p.waitForSelector(".msg.bad");
    await p.locator('[data-room="1"] select[aria-label="Room"]').selectOption("kids_room");
    await p.getByText("Save and restart").click();
    await p.waitForSelector(".msg.ok");
    await p.screenshot({ path: path.join(shots, "setup-saved-390-light.png") });
    const saved = JSON.parse(fs.readFileSync(out, "utf8"));
    const gate = saved.rooms[0].gate;
    const keepStream = saved.rooms[1].stream_url === "rtsp://192.0.2.10:7447/sample";
    const keep = saved.rooms[0].keep_listening === "binary_sensor.nursery_door=off";
    const mic = saved.rooms[2].microphone === "switch.den_voice_cough_tracker_stream" && !saved.rooms[2].camera_entity;
    const areas = saved.rooms.map((r) => r.area).join(",") === "nursery,kids_room,playroom" && saved.rooms[1].name === "Kid's Room";
    const saveOk = gate.includes("media_player.nursery_sound_machine=idle") && gate.includes("light.nursery_lamp=off") && keepStream && keep && mic && filtered && areas;
    failed ||= !saveOk;
    console.log(`save: ${saveOk ? "OK" : "FAIL"}`, gate, `stream kept: ${keepStream}`, `keep: ${keep}`, `mic: ${mic}`, `filtered: ${filtered}`, `areas: ${areas}`);
    // A new room is locked until its room is picked, then takes the area's name
    // and lists that area's microphone.
    const q = await b.newPage({ viewport: { width: 390, height: 844 }, deviceScaleFactor: 2 });
    await q.goto(`http://127.0.0.1:${PORT}/`);
    await q.waitForSelector(".verdict");
    await q.getByText("+ Add a room").click();
    const nr = q.locator('[data-room="3"]');
    await nr.scrollIntoViewIfNeeded();
    const lockedFirst = await nr.locator("fieldset").evaluate((f) => f.disabled);
    await q.screenshot({ path: path.join(shots, "setup-new-room-locked-390-light.png") });
    await nr.locator('select[aria-label="Room"]').selectOption("den");
    await nr.getByRole("button", { name: "Microphone" }).click();
    const opened = !(await nr.locator("fieldset").evaluate((f) => f.disabled));
    const denMics = await nr.locator('select[aria-label="Microphone"] option').allTextContents();
    await nr.scrollIntoViewIfNeeded();
    await q.screenshot({ path: path.join(shots, "setup-new-room-picked-390-light.png") });
    const newOk = lockedFirst && opened && denMics.join("|") === "Choose a microphone…|Den Voice";
    failed ||= !newOk;
    console.log(`new room: ${newOk ? "OK" : "FAIL"}`, `locked: ${lockedFirst}`, `opened: ${opened}`, denMics);
  } finally {
    await b.close();
    server.kill();
  }
  process.exit(failed ? 1 : 0);
})().catch((e) => { console.error(e); process.exit(1); });
