/*
 * Noise hourly card for the ESPHome noise meter
 * (https://github.com/thermitehash/ha-apps, esphome/noise-meter).
 * One bar per hour: the loudest 5-minute average of that hour (entity
 * sensor.<meter>_sound_level_5_min, a Statistics helper: time-weighted
 * average of Sound level over 5 min), the loudest 5-second average
 * (sensor.<meter>_sound_level) or the loudest split second
 * (sensor.<meter>_sound_peak). For hours before the 5-minute helper existed,
 * the card reads them from Sound level's 5-minute statistics (Home Assistant
 * keeps those for the recorder's keep period). The helper's hourly max is
 * kept in long-term statistics with no time limit. From Home Assistant's
 * long-term statistics (kept indefinitely, so the window isn't limited by
 * the recorder's purge setting). Bars are coloured by the meter's own two
 * limits, read live from its number entities, so changing "Getting loud at"
 * or "Too loud at" recolours the history at once, with no card edit.
 *
 *   type: custom:noise-hourly-card
 *   entity: sensor.<meter>_sound_level_5_min  # required (or _sound_level, _sound_peak)
 *   days: 14                            # optional, 1-60
 *   title: Loudest sound per hour       # optional
 *   start: "2026-01-01T08:00:00-06:00"   # optional: ignore hours before this
 *   gauge: true                         # optional: live gauge beside the chart
 *   tv_entity: sensor.great_room_tv_on  # optional: mark hours the TV was on
 *   tv_source: media_player.great_room_tv  # optional: backfill for tv_entity
 *
 * tv_entity is a sensor that reads 100 while the TV is on and 0 while off,
 * with state_class measurement (a template helper), so its hourly mean, the
 * share of the hour the TV was on, is kept in long-term statistics. Hours
 * before it existed are worked out from tv_source's state history while the
 * recorder still has it. Each such hour gets a mark above its bar.
 *
 * With gauge: true the card also shows the live sound level
 * (sensor.<meter>_sound_level, or gauge_entity) on a dial whose green, amber
 * and red bands sit at the same two limits. The gauge sits above the chart on
 * a phone and beside it once the card is wide enough for both.
 *
 * The limits default to number.<meter>_getting_loud_at and
 * number.<meter>_too_loud_at; set loud_entity / too_loud_entity to override.
 * The chart starts at the first hour on record and grows to `days`; once
 * the hours no longer fit the width it scrolls sideways, newest at right.
 * Tap or hover the chart to read one hour.
 */
(() => {
const VERSION = "1.5.0";
const H = 190;
const PAD = { t: 10, b: 36, l: 4 };
// Strip above the bars for "TV on" marks (only when tv_entity is set).
const MARK = { y: 6, h: 6, pad: 14 };
const TV_COLOR = "#5c6bc0";
const TV_OFF = ["off", "standby", "unavailable", "unknown"];
const AXIS_W = 30;
const HOUR = 3600000;
// Each hour gets 8 to 28 px. A short history fills from the left and grows;
// once the hours no longer fit, the chart scrolls sideways (newest at right).
const SLOT_MIN = 8;
const SLOT_MAX = 28;
const COLORS = { calm: "#43a047", loud: "#fb8c00", too: "#e53935" };
const REFRESH_MS = 5 * 60 * 1000;
const G = { cx: 100, cy: 100, r: 78, w: 16 };

class NoiseHourlyCard extends HTMLElement {
  setConfig(config) {
    if (!config || !config.entity || !/^sensor\..+_sound_(level|peak|level_5_min)$/.test(config.entity)) {
      throw new Error("entity must be a noise meter sensor.<meter>_sound_level_5_min, _sound_level or _sound_peak");
    }
    const peak = /_sound_peak$/.test(config.entity);
    const m5 = /_sound_level_5_min$/.test(config.entity);
    // What one bar is, in the card's own words.
    this._what = m5 ? "loudest 5-minute average" : peak ? "loudest split second" : "loudest 5-second average";
    const days = config.days === undefined ? 14 : Number(config.days);
    if (!Number.isFinite(days) || days < 1 || days > 60) throw new Error("days must be 1 to 60");
    if (config.start !== undefined && !Number.isFinite(Date.parse(config.start))) throw new Error("start must be a date and time");
    if (config.gauge_min !== undefined && !Number.isFinite(Number(config.gauge_min))) throw new Error("gauge_min must be a number");
    if (config.gauge_max !== undefined && !Number.isFinite(Number(config.gauge_max))) throw new Error("gauge_max must be a number");
    const base = config.entity.replace(/^sensor\./, "").replace(/_sound_(level_5_min|level|peak)$/, "");
    this._config = {
      title: m5 ? "Loudest 5-minute average per hour" : peak ? "Loudest moment per hour" : "Loudest 5-second average per hour",
      fill_entity: m5 ? `sensor.${base}_sound_level` : null,
      loud_entity: `number.${base}_getting_loud_at`,
      too_loud_entity: `number.${base}_too_loud_at`,
      gauge_entity: `sensor.${base}_sound_level`,
      gauge_min: 30,
      gauge_max: 100,
      ...config,
      days,
    };
    this._config.gauge_min = Number(this._config.gauge_min);
    this._config.gauge_max = Number(this._config.gauge_max);
    if (this._config.gauge_max <= this._config.gauge_min) throw new Error("gauge_max must be above gauge_min");
    this._data = null;
    this._fetchedAt = 0;
    this._sel = null;
    if (!this.shadowRoot) {
      this.attachShadow({ mode: "open" });
      this.shadowRoot.innerHTML = `<style>
        :host{display:block}
        ha-card{padding:0 16px 14px;overflow:hidden}
        h1{font-size:24px;font-weight:400;margin:0;padding:20px 0 6px;color:var(--ha-card-header-color,var(--primary-text-color))}
        .sum{font-size:14px;line-height:1.5;color:var(--primary-text-color)}
        .plot{display:flex;margin-top:8px}
        .yax{flex:0 0 ${AXIS_W}px;width:${AXIS_W}px;height:${H}px;display:block}
        .scroll{flex:1 1 auto;min-width:0;overflow-x:auto;overflow-y:hidden;scrollbar-width:thin;overscroll-behavior-x:contain}
        .bars{display:block;height:${H}px}
        .axis{fill:var(--secondary-text-color);font-size:11px}
        .grid{stroke:var(--divider-color)}
        .lim{stroke-dasharray:4 3;stroke-width:1}
        .sel{stroke:var(--primary-text-color);stroke-width:1}
        .empty{fill:var(--secondary-text-color);font-size:13px}
        .legend{display:flex;gap:14px;flex-wrap:wrap;font-size:12px;color:var(--secondary-text-color);margin-top:4px}
        .legend i{display:inline-block;width:10px;height:10px;border-radius:2px;margin-right:4px;vertical-align:-1px}
        .note{font-size:12px;color:var(--secondary-text-color);margin-top:4px;min-height:16px}
        .wrap{display:flex;flex-wrap:wrap;gap:8px 20px;align-items:center}
        .gauge{flex:1 1 200px;max-width:260px;margin:0 auto;text-align:center}
        .gauge[hidden]{display:none}
        .gauge svg{height:auto;margin:4px 0 0;touch-action:auto}
        .gauge .val{font-size:30px;font-weight:500;fill:var(--primary-text-color)}
        .gauge .unit{font-size:13px;fill:var(--secondary-text-color)}
        .gauge .end{font-size:10px;fill:var(--secondary-text-color)}
        .gauge .state{font-size:15px;font-weight:500;margin-top:-2px}
        .gauge .cap{font-size:12px;color:var(--secondary-text-color)}
        .main{flex:999 1 320px;min-width:0}
      </style><ha-card><h1></h1><div class="wrap"><div class="gauge" hidden></div>
      <div class="main"><div class="sum"></div><div class="chart"></div>
      <div class="legend"></div><div class="note"></div></div></div></ha-card>`;
      this._ro = new ResizeObserver(() => this._render());
      this._ro.observe(this);
      const chart = this.shadowRoot.querySelector(".chart");
      const pick = (ev) => this._pick(ev);
      chart.addEventListener("pointermove", pick);
      chart.addEventListener("pointerdown", pick);
    }
    this._render();
  }

  set hass(hass) {
    const first = !this._hass;
    this._hass = hass;
    if (first || Date.now() - this._fetchedAt > REFRESH_MS) this._fetch();
    this._render();
  }

  connectedCallback() {
    this._timer = setInterval(() => this._fetch(), REFRESH_MS);
  }

  disconnectedCallback() {
    clearInterval(this._timer);
  }

  getCardSize() {
    return 5;
  }

  static getStubConfig(hass) {
    const id = Object.keys((hass && hass.states) || {}).find((e) => /^sensor\..+_sound_level_5_min$/.test(e)) ||
      Object.keys((hass && hass.states) || {}).find((e) => /^sensor\..+_sound_level$/.test(e));
    return { entity: id || "sensor.noise_meter_sound_level" };
  }

  async _fetch() {
    if (!this._hass || !this._config || this._loading) return;
    this._loading = true;
    this._fetchedAt = Date.now();
    const end = new Date();
    const start = new Date(end.getTime() - this._config.days * 86400000);
    start.setMinutes(0, 0, 0);
    // Hours before `start` (e.g. before the meter reached its spot) are left out.
    const from = this._config.start !== undefined ? Date.parse(this._config.start) : -Infinity;
    try {
      const res = await this._hass.callWS({
        type: "recorder/statistics_during_period",
        start_time: start.toISOString(),
        end_time: end.toISOString(),
        statistic_ids: [this._config.entity],
        period: "hour",
        types: ["max"],
      });
      const ts = (r) => (typeof r.start === "number" ? r.start : Date.parse(r.start));
      let rows = ((res && res[this._config.entity]) || [])
        .map((r) => ({ t: ts(r), v: r.max }))
        .filter((r) => Number.isFinite(r.t) && typeof r.v === "number");
      if (this._config.fill_entity) rows = await this._fill(rows, start, end, ts);
      const tv = this._config.tv_entity ? await this._fetchTv(start, end, ts) : null;
      this._data = {
        start: start.getTime(),
        end: end.getTime(),
        rows: rows.filter((r) => r.t + 3600000 > from),
        tv,
      };
      this._error = null;
    } catch (e) {
      this._error = (e && e.message) || String(e);
    }
    this._loading = false;
    this._render();
  }

  // Hours before the 5-minute helper existed (and its first, partial hour):
  // take each hour's loudest 5-minute average from Sound level's 5-minute
  // statistics (fixed 5-minute blocks, so it can read a little lower than
  // the helper's rolling average).
  async _fill(rows, start, end, ts) {
    const H1 = 3600000;
    const upTo = Math.min(end.getTime(), rows.length ? rows[0].t + H1 : end.getTime());
    if (upTo <= start.getTime()) return rows;
    const id = this._config.fill_entity;
    const res = await this._hass.callWS({
      type: "recorder/statistics_during_period",
      start_time: start.toISOString(),
      end_time: new Date(upTo).toISOString(),
      statistic_ids: [id],
      period: "5minute",
      types: ["mean"],
    });
    const bins = ((res && res[id]) || [])
      .map((r) => ({ t: ts(r), v: r.mean }))
      .filter((r) => Number.isFinite(r.t) && typeof r.v === "number")
      .sort((a, b) => a.t - b.t);
    const byHour = new Map();
    bins.forEach((b) => {
      const avg = b.v;
      const h = Math.floor(b.t / H1) * H1;
      byHour.set(h, Math.max(byHour.get(h) ?? -Infinity, avg));
    });
    const merged = new Map(rows.map((r) => [r.t, r.v]));
    for (const [h, v] of byHour) merged.set(h, Math.max(merged.get(h) ?? -Infinity, v));
    return [...merged].map(([t, v]) => ({ t, v })).sort((a, b) => a.t - b.t);
  }

  // Minutes the TV was on, per hour start (ms). Long-term statistics of
  // tv_entity (hourly mean of 0/100) where they exist; before them, and for
  // their first partial hour, tv_source's state history.
  async _fetchTv(start, end, ts) {
    const H1 = 3600000;
    const id = this._config.tv_entity;
    const res = await this._hass.callWS({
      type: "recorder/statistics_during_period",
      start_time: start.toISOString(),
      end_time: end.toISOString(),
      statistic_ids: [id],
      period: "hour",
      types: ["mean"],
    });
    const tv = new Map();
    for (const r of (res && res[id]) || []) {
      const t = ts(r);
      if (Number.isFinite(t) && typeof r.mean === "number") tv.set(t, (r.mean / 100) * 60);
    }
    const src = this._config.tv_source;
    const known = [...tv.keys()].sort((a, b) => a - b);
    const upTo = Math.min(end.getTime(), known.length ? known[0] + H1 : end.getTime());
    if (!src || upTo <= start.getTime()) return tv;
    let hist;
    try {
      hist = await this._hass.callWS({
        type: "history/history_during_period",
        start_time: start.toISOString(),
        end_time: new Date(upTo).toISOString(),
        entity_ids: [src],
        minimal_response: true,
        no_attributes: true,
        significant_changes_only: false,
      });
    } catch (e) {
      return tv;
    }
    const pts = ((hist && hist[src]) || [])
      .map((p) => ({ t: (p.lu ?? p.lc) * 1000, on: !TV_OFF.includes(p.s) }))
      .filter((p) => Number.isFinite(p.t))
      .sort((a, b) => a.t - b.t);
    // Minutes on per hour from the history; the higher of the two sources wins.
    const acc = new Map();
    pts.forEach((p, i) => {
      if (!p.on) return;
      const a = Math.max(p.t, start.getTime());
      const b = i + 1 < pts.length ? pts[i + 1].t : upTo;
      for (let h = Math.floor(a / H1) * H1; h < b; h += H1) {
        const m = (Math.min(b, h + H1) - Math.max(a, h)) / 60000;
        if (m > 0) acc.set(h, (acc.get(h) || 0) + m);
      }
    });
    for (const [h, m] of acc) tv.set(h, Math.min(60, Math.max(tv.get(h) ?? 0, m)));
    return tv;
  }

  _limits() {
    const num = (id) => {
      const s = this._hass && this._hass.states[id];
      const v = s ? parseFloat(s.state) : NaN;
      return Number.isFinite(v) ? v : null;
    };
    return { loud: num(this._config.loud_entity), too: num(this._config.too_loud_entity) };
  }

  _color(v, lim) {
    if (lim.too !== null && v >= lim.too) return COLORS.too;
    if (lim.loud !== null && v >= lim.loud) return COLORS.loud;
    return COLORS.calm;
  }

  _pick(ev) {
    if (ev.type === "pointermove" && ev.pointerType !== "mouse") return;
    const g = this._g;
    const svg = this.shadowRoot.querySelector(".bars");
    if (!g || !svg || !this._data || !this._data.rows.length) return;
    const x = ev.clientX - svg.getBoundingClientRect().left;
    const t = g.first + Math.floor((x - PAD.l) / g.slot) * HOUR;
    const hit = this._data.rows.find((r) => r.t === t);
    if (hit && (!this._sel || this._sel.t !== hit.t)) {
      this._sel = hit;
      this._render();
    }
  }

  // Live dial: three bands at the meter's two limits, a needle at the
  // current 5-second average, and the band's name under it.
  _renderGauge(lim) {
    const el = this.shadowRoot.querySelector(".gauge");
    el.hidden = !this._config.gauge;
    if (!this._config.gauge) return;
    const { gauge_min: lo, gauge_max: hi } = this._config;
    const s = this._hass.states[this._config.gauge_entity];
    const v = s ? parseFloat(s.state) : NaN;
    const f = (x) => Math.min(1, Math.max(0, (x - lo) / (hi - lo)));
    const pt = (fr, r = G.r) => {
      const a = Math.PI * (1 - fr);
      return `${(G.cx + r * Math.cos(a)).toFixed(2)} ${(G.cy - r * Math.sin(a)).toFixed(2)}`;
    };
    const arc = (a, b, c) => (b - a > 0.001 ? `<path d="M ${pt(a)} A ${G.r} ${G.r} 0 0 1 ${pt(b)}" stroke="${c}" stroke-width="${G.w}" fill="none"/>` : "");
    const fl = lim.loud !== null ? f(lim.loud) : 1;
    const ft = lim.too !== null ? Math.max(fl, f(lim.too)) : 1;
    let svg = `<svg viewBox="0 0 200 142" role="img" aria-label="Sound level now">`;
    svg += arc(0, fl, COLORS.calm) + arc(fl, ft, COLORS.loud) + arc(ft, 1, COLORS.too);
    svg += `<text class="end" x="${G.cx - G.r}" y="${G.cy + 16}" text-anchor="middle">${lo}</text>`;
    svg += `<text class="end" x="${G.cx + G.r}" y="${G.cy + 16}" text-anchor="middle">${hi}</text>`;
    let label = "No reading";
    let color = "var(--secondary-text-color)";
    if (Number.isFinite(v)) {
      color = this._color(v, lim);
      label = color === COLORS.too ? "Too loud" : color === COLORS.loud ? "Getting loud" : "Calm";
      const [nx, ny] = pt(f(v), G.r - 4).split(" ");
      svg += `<line class="needle" x1="${G.cx}" y1="${G.cy}" x2="${nx}" y2="${ny}" stroke="var(--primary-text-color)" stroke-width="3" stroke-linecap="round"/>`;
      svg += `<circle cx="${G.cx}" cy="${G.cy}" r="5" fill="var(--primary-text-color)"/>`;
      svg += `<text class="val" x="${G.cx}" y="${G.cy + 38}" text-anchor="middle">${Math.round(v)}<tspan class="unit" dx="3">dB</tspan></text>`;
    } else {
      svg += `<text class="val" x="${G.cx}" y="${G.cy + 38}" text-anchor="middle">–</text>`;
    }
    el.innerHTML = svg + `</svg><div class="state" style="color:${color}">${label}</div><div class="cap">Now</div>`;
  }

  _render() {
    if (!this._config || !this.shadowRoot) return;
    const root = this.shadowRoot;
    root.querySelector("h1").textContent = this._config.title;
    root.querySelector("h1").style.display = this._config.title ? "" : "none";
    if (!this._hass) return;
    const lim = this._limits();
    this._renderGauge(lim);
    const fmtH = (t) => new Date(t).toLocaleString([], { weekday: "short", hour: "numeric" });
    const legend = [
      [COLORS.calm, lim.loud !== null ? `Calm (< ${lim.loud} dB)` : "Calm"],
      [COLORS.loud, lim.loud !== null ? `Getting loud (${lim.loud}+)` : "Getting loud"],
      [COLORS.too, lim.too !== null ? `Too loud (${lim.too}+)` : "Too loud"],
    ];
    if (this._config.tv_entity) legend.push([TV_COLOR, "TV on"]);
    root.querySelector(".legend").innerHTML = legend.map(([c, t]) => `<span><i style="background:${c}"></i>${t}</span>`).join("");
    const chart = root.querySelector(".chart");
    const sum = root.querySelector(".sum");
    const note = root.querySelector(".note");
    if (this._error) {
      sum.textContent = "";
      chart.innerHTML = "";
      note.textContent = `Couldn't read statistics: ${this._error}`;
      return;
    }
    if (!this._data) {
      sum.textContent = "Loading…";
      chart.innerHTML = "";
      note.textContent = "";
      return;
    }
    const { rows } = this._data;
    const tv = this._data.tv;
    const tvMin = (t) => (tv ? tv.get(t) || 0 : 0);
    const tvOn = (t) => tvMin(t) >= 0.5;
    const old = chart.querySelector(".scroll");
    // Stay pinned to the newest hour unless the reader has swiped back.
    const keep = { left: old ? old.scrollLeft : 0, right: this._atRight !== false };
    const view = Math.max(160, (chart.clientWidth || 340) - AXIS_W);
    const nowHour = Math.floor(Date.now() / HOUR) * HOUR;
    const first = rows.length ? rows[0].t : nowHour;
    const last = Math.max(first, nowHour - HOUR, rows.length ? rows[rows.length - 1].t : first);
    const n = Math.round((last - first) / HOUR) + 1;
    const slot = Math.min(SLOT_MAX, Math.max(SLOT_MIN, (view - PAD.l - 2) / n));
    const w = Math.max(view, PAD.l + n * slot + 2);
    const bw = Math.max(2, slot - Math.max(1, Math.round(slot * 0.2)));
    this._g = { first, slot };
    const X = (t) => PAD.l + ((t - first) / HOUR) * slot;
    const y0 = PAD.t + (tv ? MARK.pad : 0), y1 = H - PAD.b;
    const vals = rows.map((r) => r.v);
    const yMin = Math.min(30, ...vals.map((v) => Math.floor(v / 10) * 10));
    const yMax = Math.max(90, (lim.too || 0) + 10, ...vals.map((v) => Math.ceil(v / 10) * 10));
    const Y = (v) => y1 - ((v - yMin) / (yMax - yMin)) * (y1 - y0);
    let ax = `<svg class="yax" viewBox="0 0 ${AXIS_W} ${H}">`;
    let svg = `<svg class="bars" width="${w}" height="${H}" viewBox="0 0 ${w} ${H}">`;
    for (let v = yMin; v <= yMax; v += 10) {
      ax += `<text class="axis" x="${AXIS_W - 4}" y="${Y(v) + 4}" text-anchor="end">${v}</text>`;
      svg += `<line class="grid" x1="0" x2="${w}" y1="${Y(v)}" y2="${Y(v)}"/>`;
    }
    // Hour marks every 2 to 6 h (by slot width) and a date under each midnight (and under the
    // first hour), thinned when the slots are narrow.
    const hourLbl = (h) => (h === 0 ? "12a" : h === 12 ? "12p" : h < 12 ? `${h}a` : `${h - 12}p`);
    const dateLbl = (t) => new Date(t).toLocaleDateString([], { weekday: "short", month: "numeric", day: "numeric" });
    const hourEvery = [1, 2, 3, 6].find((e) => slot * e >= 30) || 6;
    const dayEvery = Math.max(1, Math.ceil(76 / (slot * 24)));
    let lastDate = -Infinity;
    for (let k = 0; k < n; k++) {
      const t = first + k * HOUR;
      const h = new Date(t).getHours();
      const x = X(t);
      if (h === 0) svg += `<line class="grid" x1="${x}" x2="${x}" y1="${y0}" y2="${y1 + 4}"/>`;
      if ((h % hourEvery === 0 || k === 0) && slot * hourEvery >= 30) svg += `<text class="axis" x="${x + 1}" y="${H - 21}">${hourLbl(h)}</text>`;
      if ((k === 0 || h === 0) && t - lastDate >= dayEvery * 86400000 - HOUR && x + 64 <= w + (k === 0 ? 64 : 0)) {
        svg += `<text class="axis day" x="${x + 1}" y="${H - 6}">${dateLbl(t)}</text>`;
        lastDate = t;
      }
    }
    for (const r of rows) {
      const y = Y(r.v);
      svg += `<rect class="bar" x="${X(r.t)}" y="${y}" width="${bw}" height="${Math.max(0.5, y1 - y)}" rx="${bw >= 6 ? 1.5 : 0}" fill="${this._color(r.v, lim)}"/>`;
    }
    // TV marks: one above each hour (with a bar) the TV was on in.
    if (tv) {
      for (const r of rows) {
        // Full slot width, so TV-on hours in a row join into one band.
        if (tvOn(r.t)) svg += `<rect class="tv" x="${X(r.t)}" y="${MARK.y}" width="${slot}" height="${MARK.h}" fill="${TV_COLOR}"/>`;
      }
      ax += `<text class="axis" x="${AXIS_W - 4}" y="${MARK.y + MARK.h}" text-anchor="end">TV</text>`;
    }
    for (const [v, c] of [[lim.loud, COLORS.loud], [lim.too, COLORS.too]]) {
      if (v !== null && v >= yMin && v <= yMax) svg += `<line class="lim" x1="0" x2="${w}" y1="${Y(v)}" y2="${Y(v)}" stroke="${c}"/>`;
    }
    if (this._sel) {
      const x = X(this._sel.t) + bw / 2;
      svg += `<line class="sel" x1="${x}" x2="${x}" y1="${y0}" y2="${y1}"/>`;
    }
    if (!rows.length) svg += `<text class="empty" x="${w / 2}" y="${(y0 + y1) / 2}" text-anchor="middle">No hourly data yet</text>`;
    chart.innerHTML = `<div class="plot">${ax}</svg><div class="scroll">${svg}</svg></div></div>`;
    const sc = chart.querySelector(".scroll");
    sc.scrollLeft = keep.right ? sc.scrollWidth : keep.left;
    sc.addEventListener("scroll", () => { this._atRight = sc.scrollLeft + sc.clientWidth >= sc.scrollWidth - 2; }, { passive: true });
    if (rows.length) {
      const top = rows.reduce((a, b) => (b.v > a.v ? b : a));
      const too = lim.too === null ? 0 : rows.filter((r) => r.v >= lim.too).length;
      const loud = lim.loud === null ? 0 : rows.filter((r) => r.v >= lim.loud && (lim.too === null || r.v < lim.too)).length;
      const hrs = (k) => `${k} hour${k === 1 ? "" : "s"}`;
      sum.textContent = `Each bar is the hour's ${this._what}. Loudest: ${Math.round(top.v)} dB on ${fmtH(top.t)}. ${hrs(rows.length)} measured: ${too} too loud, ${loud} getting loud, ${rows.length - too - loud} calm.${tv ? ` TV on in ${rows.filter((r) => tvOn(r.t)).length} of them.` : ""}`;
    } else {
      sum.textContent = `Each bar will be the hour's ${this._what}.`;
    }
    note.textContent = this._sel
      ? `${fmtH(this._sel.t)}: ${this._what} ${Math.round(this._sel.v)} dB` +
        (tv ? (tvOn(this._sel.t) ? `, TV on ${Math.max(1, Math.round(tvMin(this._sel.t)))} min` : ", TV off") : "")
      : rows.length ? (n * slot > view ? "Swipe for earlier hours. " : "") + "Tap a bar to read its hour." : "";
  }
}

if (!customElements.get("noise-hourly-card")) {
  customElements.define("noise-hourly-card", NoiseHourlyCard);
  window.customCards = window.customCards || [];
  window.customCards.push({
    type: "noise-hourly-card",
    name: "Noise hourly",
    description: "Loudest 5-minute average per hour from a noise meter, coloured by its limits, with optional TV-on marks.",
  });
  console.info(`%c noise-hourly-card ${VERSION} `, "background:#43a047;color:#fff");
}
})();
