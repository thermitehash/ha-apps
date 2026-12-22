/*
 * Noise hourly card for the ESPHome noise meter
 * (https://github.com/thermitehash/ha-apps, esphome/noise-meter).
 * One bar per hour: the loudest moment of that hour, from Home Assistant's
 * long-term statistics (kept indefinitely, so the window isn't limited by
 * the recorder's purge setting). Bars are coloured by the meter's own two
 * limits, read live from its number entities, so changing "Getting loud at"
 * or "Too loud at" recolours the history at once, with no card edit.
 *
 *   type: custom:noise-hourly-card
 *   entity: sensor.<meter>_sound_peak   # required
 *   days: 14                            # optional, 1-60
 *   title: Loudest sound per hour       # optional
 *   start: "2026-01-01T08:00:00-06:00"   # optional: ignore hours before this
 *   gauge: true                         # optional: live gauge beside the chart
 *
 * With gauge: true the card also shows the live sound level
 * (sensor.<meter>_sound_level, or gauge_entity) on a dial whose green, amber
 * and red bands sit at the same two limits. The gauge sits above the chart on
 * a phone and beside it once the card is wide enough for both.
 *
 * The limits default to number.<meter>_getting_loud_at and
 * number.<meter>_too_loud_at; set loud_entity / too_loud_entity to override.
 * Tap or hover the chart to read one hour.
 */
(() => {
const VERSION = "1.1.0";
const H = 190;
const PAD = { l: 30, r: 8, t: 10, b: 22 };
const COLORS = { calm: "#43a047", loud: "#fb8c00", too: "#e53935" };
const REFRESH_MS = 5 * 60 * 1000;
const G = { cx: 100, cy: 100, r: 78, w: 16 };

class NoiseHourlyCard extends HTMLElement {
  setConfig(config) {
    if (!config || !config.entity || !/^sensor\..+_sound_peak$/.test(config.entity)) {
      throw new Error("entity must be a noise meter sensor.<meter>_sound_peak");
    }
    const days = config.days === undefined ? 14 : Number(config.days);
    if (!Number.isFinite(days) || days < 1 || days > 60) throw new Error("days must be 1 to 60");
    if (config.start !== undefined && !Number.isFinite(Date.parse(config.start))) throw new Error("start must be a date and time");
    if (config.gauge_min !== undefined && !Number.isFinite(Number(config.gauge_min))) throw new Error("gauge_min must be a number");
    if (config.gauge_max !== undefined && !Number.isFinite(Number(config.gauge_max))) throw new Error("gauge_max must be a number");
    const base = config.entity.replace(/^sensor\./, "").replace(/_sound_peak$/, "");
    this._config = {
      title: "Loudest sound per hour",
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
        svg{display:block;width:100%;height:${H}px;margin-top:8px;overflow:visible;touch-action:pan-y}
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
    const id = Object.keys((hass && hass.states) || {}).find((e) => /^sensor\..+_sound_peak$/.test(e));
    return { entity: id || "sensor.noise_meter_sound_peak" };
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
      const rows = (res && res[this._config.entity]) || [];
      this._data = {
        start: start.getTime(),
        end: end.getTime(),
        rows: rows
          .map((r) => ({ t: typeof r.start === "number" ? r.start : Date.parse(r.start), v: r.max }))
          .filter((r) => Number.isFinite(r.t) && typeof r.v === "number" && r.t + 3600000 > from),
      };
      this._error = null;
    } catch (e) {
      this._error = (e && e.message) || String(e);
    }
    this._loading = false;
    this._render();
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

  _geom() {
    const w = Math.max(200, this.shadowRoot.querySelector(".chart").clientWidth || 340);
    return { w, x0: PAD.l, x1: w - PAD.r, y0: PAD.t, y1: H - PAD.b };
  }

  _pick(ev) {
    if (!this._data || !this._data.rows.length) return;
    const svg = this.shadowRoot.querySelector(".chart svg");
    if (!svg) return;
    const box = svg.getBoundingClientRect();
    const g = this._geom();
    const x = ((ev.clientX - box.left) / box.width) * g.w;
    const t = this._data.start + ((x - g.x0) / (g.x1 - g.x0)) * (this._data.end - this._data.start);
    let best = null;
    for (const r of this._data.rows) {
      if (best === null || Math.abs(r.t + 1800000 - t) < Math.abs(best.t + 1800000 - t)) best = r;
    }
    if (best && (!this._sel || this._sel.t !== best.t)) {
      this._sel = best;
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
    root.querySelector(".legend").innerHTML = legend.map(([c, t]) => `<span><i style="background:${c}"></i>${t}</span>`).join("");
    const chart = root.querySelector(".chart");
    const sum = root.querySelector(".sum");
    const note = root.querySelector(".note");
    const g = this._geom();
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
    const { rows, start, end } = this._data;
    const span = end - start;
    const X = (t) => g.x0 + ((t - start) / span) * (g.x1 - g.x0);
    const vals = rows.map((r) => r.v);
    const yMin = Math.min(30, ...vals.map((v) => Math.floor(v / 10) * 10));
    const yMax = Math.max(90, (lim.too || 0) + 10, ...vals.map((v) => Math.ceil(v / 10) * 10));
    const Y = (v) => g.y1 - ((v - yMin) / (yMax - yMin)) * (g.y1 - g.y0);
    let svg = `<svg viewBox="0 0 ${g.w} ${H}" preserveAspectRatio="none">`;
    for (let v = yMin; v <= yMax; v += 10) {
      svg += `<line class="grid" x1="${g.x0}" x2="${g.x1}" y1="${Y(v)}" y2="${Y(v)}"/>`;
      svg += `<text class="axis" x="${g.x0 - 4}" y="${Y(v) + 4}" text-anchor="end">${v}</text>`;
    }
    // Midnight ticks, labelled often enough to stay readable at phone width.
    const dayMs = 86400000;
    const nDays = Math.ceil(span / dayMs);
    const every = Math.max(1, Math.ceil(nDays / Math.max(1, Math.floor((g.x1 - g.x0) / 46))));
    const d = new Date(start);
    d.setHours(24, 0, 0, 0);
    for (let i = 0; d.getTime() < end; i++, d.setDate(d.getDate() + 1)) {
      const x = X(d.getTime());
      svg += `<line class="grid" x1="${x}" x2="${x}" y1="${g.y0}" y2="${g.y1 + 4}"/>`;
      if (i % every === 0) {
        const label = d.toLocaleDateString([], nDays > 7 ? { month: "numeric", day: "numeric" } : { weekday: "short" });
        svg += `<text class="axis" x="${x + 2}" y="${H - 6}">${label}</text>`;
      }
    }
    const bw = Math.max(1, ((g.x1 - g.x0) * 3600000) / span - (span > 3 * dayMs ? 0 : 1));
    for (const r of rows) {
      const y = Y(r.v);
      svg += `<rect class="bar" x="${X(r.t)}" y="${y}" width="${bw}" height="${Math.max(0.5, g.y1 - y)}" fill="${this._color(r.v, lim)}"/>`;
    }
    for (const [v, c] of [[lim.loud, COLORS.loud], [lim.too, COLORS.too]]) {
      if (v !== null && v >= yMin && v <= yMax) svg += `<line class="lim" x1="${g.x0}" x2="${g.x1}" y1="${Y(v)}" y2="${Y(v)}" stroke="${c}"/>`;
    }
    if (this._sel) {
      const x = X(this._sel.t) + bw / 2;
      svg += `<line class="sel" x1="${x}" x2="${x}" y1="${g.y0}" y2="${g.y1}"/>`;
    }
    if (!rows.length) svg += `<text class="empty" x="${(g.x0 + g.x1) / 2}" y="${(g.y0 + g.y1) / 2}" text-anchor="middle">No hourly data yet</text>`;
    chart.innerHTML = svg + "</svg>";
    if (rows.length) {
      const top = rows.reduce((a, b) => (b.v > a.v ? b : a));
      const tooMany = lim.too === null ? 0 : rows.filter((r) => r.v >= lim.too).length;
      const loudMany = lim.loud === null ? 0 : rows.filter((r) => r.v >= lim.loud && (lim.too === null || r.v < lim.too)).length;
      sum.textContent = `Loudest: ${Math.round(top.v)} dB (${fmtH(top.t)}). Hours too loud: ${tooMany}, getting loud: ${loudMany}, of ${rows.length}.`;
    } else {
      sum.textContent = `Last ${this._config.days} days`;
    }
    note.textContent = this._sel
      ? `${fmtH(this._sel.t)}: loudest ${Math.round(this._sel.v)} dB`
      : rows.length ? "Tap the chart to read an hour." : "";
  }
}

if (!customElements.get("noise-hourly-card")) {
  customElements.define("noise-hourly-card", NoiseHourlyCard);
  window.customCards = window.customCards || [];
  window.customCards.push({
    type: "noise-hourly-card",
    name: "Noise hourly",
    description: "Loudest sound per hour from a noise meter, coloured by its limits.",
  });
  console.info(`%c noise-hourly-card ${VERSION} `, "background:#43a047;color:#fff");
}
})();
