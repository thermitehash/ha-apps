const boot = JSON.parse(document.body.dataset.boot);
const $ = (id) => document.getElementById(id);
const el = (tag, props = {}, ...kids) => {
  const node = Object.assign(document.createElement(tag), props);
  node.append(...kids.filter((kid) => kid || kid === 0));
  return node;
};
const names = {
  department: "department folder", speech_entity: "speech-to-text entity",
  ai_entity: "AI task entity",
};
const levels = {
  critical: "Critical (sounds on silent)", "time-sensitive": "Time-sensitive",
  active: "Normal", passive: "Quiet", none: "Don't notify",
};
const risks = {
  high: "Possible risk to home", watch: "Near home", none: "No risk to home seen",
  unknown: "Risk to home unknown",
};
let data = { calls: [], departments: [], gaps: {}, rules: [], home: null, missing: [],
  recordings: { count: 0, bytes: 0, waiting: 0 }, settings: {}, misheard: [] };
let shown = "";
let editing = null;

async function api(path, body, raw = false) {
  const options = body === undefined ? {} : {
    method: "POST", body: raw ? body : JSON.stringify(body),
  };
  const resp = await fetch(boot.base + path, {
    ...options, headers: { "X-CSRF": boot.csrf },
  });
  const type = resp.headers.get("Content-Type") || "";
  const answer = type.includes("json") ? await resp.json() : { error: await resp.text() };
  if (!resp.ok) throw new Error(answer.error || "Something went wrong");
  return answer;
}

/* Quick stats */

function since(iso) {
  const minutes = Math.max(0, Math.floor((Date.now() - new Date(iso)) / 60000));
  if (minutes < 60) return `${minutes}m`;
  const hours = Math.floor(minutes / 60);
  return hours < 24 ? `${hours}h` : `${Math.floor(hours / 24)}d`;
}

function drawStats() {
  const { last, first_alarm: alarm, week } = data.stats;
  // The color is a small dot, and the word beside it says the same.
  const stat = (value, label, note, color) => el("div", { className: "stat" },
    el("strong", { textContent: value }), el("span", { textContent: label }),
    el("span", { className: "note" }, note && el("i", { className: color }), note));
  const paces = { quieter: "Quieter", usual: "Usual", busier: "Busier" };
  const seven = stat(week.count, "Past 7 days", paces[week.pace] || "", week.pace);
  if (week.pace) seven.title = `Usually about ${week.usual} a week`;
  $("stats").replaceChildren(
    stat(last ? since(last.at) : "None", "Last call", last?.level || "",
      last?.level && levelClass(last.level)),
    stat(alarm ? since(alarm.at) : "None", "First Alarm",
      alarm?.mutual_aid ? "Mutual aid" : "", "first-alarm"),
    seven);
}

/* Calls */

const repeatsOf = (call) => data.calls.filter((c) => c.repeat_of === call.key).reverse();
const pageNumber = (call) => (call.page_number ? ` · page ${call.page_number}` : "");

function gapNote(day) {
  const gap = data.gaps[day];
  if (!gap) return "";
  const date = new Date(`${day}T12:00`).toLocaleDateString([], { month: "short", day: "numeric" });
  const one = gap.missing.length === 1;
  return el("p", { className: "warn gap", textContent: `${date}: page${one ? "" : "s"} `
    + `${gap.missing.join(", ")} ${one ? "isn't" : "aren't"} in the app. The newest is ${gap.latest}.`
    + (gap.unnumbered ? ` ${gap.unnumbered} saved without a number may be among them.` : "") });
}

function callList() {
  const nodes = [];
  let day = "";
  // A repeat is shown inside its call, but its day still shows any gap.
  for (const call of data.calls) {
    if (call.paged_at.slice(0, 10) !== day) {
      day = call.paged_at.slice(0, 10);
      nodes.push(gapNote(day));
    }
    if (!call.repeat_of) nodes.push(card(call));
  }
  return nodes.filter(Boolean);
}

const when = (iso) => new Date(iso).toLocaleString([], {
  weekday: "short", month: "short", day: "numeric", year: "numeric",
  hour: "numeric", minute: "2-digit",
});

function act(label, run, className = "") {
  const button = el("button", { type: "button", textContent: label, className });
  button.onclick = async () => {
    if (className === "delete" && !button.dataset.sure) {
      button.dataset.sure = "1";
      button.textContent = "Tap again to delete";
      return;
    }
    button.disabled = true;
    try { await run(); $("error").textContent = ""; }
    catch (err) {
      (document.querySelector("#page .error") || $("error")).textContent = err.message;
      button.disabled = false;
      return;
    }
    button.disabled = false;
    await refresh(true);
  };
  return button;
}

function link(textContent, onclick, className = "") {
  return Object.assign(el("button", { type: "button", textContent, className }), { onclick });
}

function helpBanner() {
  const waiting = data.calls.filter((call) => call.needs.length);
  if (waiting.length < 2) return "";
  const sorted = waiting.filter(answerFor).length;
  const left = waiting.filter((call) => call.transcript && !answerFor(call));
  const ask = boot.sorts && (asking || left.length > 0) && link("Ask AI", () => askAll(left));
  if (ask) ask.disabled = Boolean(asking);
  const text = asking ? `The AI has looked at ${asking.done} of ${asking.total}. You can start already.`
    : sorted ? `The AI looked at ${sorted === waiting.length ? "all" : sorted} of them. `
      + "Nothing is saved until you check a page and press Save."
      : "The app wasn't sure about some details. Listen and fill them in.";
  return el("div", { className: "card" },
    el("h2", { textContent: `${waiting.length} pages need your help` }),
    el("p", { textContent: text, role: "status" }),
    !asking && askFailed && el("p", { className: "error", textContent: askFailed }),
    el("div", { className: "row" },
      link("Start", () => open(waiting[0].key, true), "primary"), ask));
}

/** What the app wasn't sure of, until someone has corrected the call. */
function doubts(call) {
  const settled = call.reviewed || Object.keys(call.corrected).length > 0;
  return !settled && call.unsure
    && el("p", { className: "warn", textContent: `Check: ${call.unsure}` });
}

/** The business and address, opening the map. Plain, so the level is a card's only strong color. */
function mapRow(call) {
  const unknown = call.latitude === null && "Unknown location";
  if (!call.maps_url && !unknown) return "";
  const place = [call.address || unknown || "Place set by hand",
    call.address && call.room_label].filter(Boolean).join(", ");
  const pin = draw("svg", { viewBox: "0 0 24 24", width: 22, height: 22, "aria-hidden": "true" });
  pin.append(draw("path", { d: "M12 2a7 7 0 0 0-7 7c0 5.2 7 13 7 13s7-7.8 7-13a7 7 0 0 0-7-7Z"
    + "m0 9.5a2.5 2.5 0 1 1 0-5 2.5 2.5 0 0 1 0 5Z" }));
  const row = el(call.maps_url ? "a" : "div", { className: "map",
    ...(call.maps_url && { href: call.maps_url, target: "_blank", rel: "noopener noreferrer" }) },
    pin, el("span", { className: "place" },
      call.business && el("strong", { textContent: call.business }),
      el(call.business ? "span" : "strong", { textContent: place }),
      call.address && unknown && el("span", { className: "muted", textContent: unknown })),
    call.maps_url && el("span", { className: "muted", textContent: "Map ›" }));
  if (call.maps_url) row.setAttribute("aria-label", `Map: ${[call.business, place].filter(Boolean).join(", ")}`);
  return row;
}

/** Same address and room as an earlier call, and age and sex fit. */
function repeatPatient(call) {
  const earlier = data.calls.filter((other) => call.same_patient.includes(other.key));
  if (!earlier.length || call.repeat_of) return "";
  return el("div", { className: "warn" },
    el("strong", { textContent: "Possible repeat patient" }),
    ...earlier.slice(0, 3).map((other) => el("div", {
      textContent: `Same room: ${when(other.paged_at)}, ${other.title}` })));
}

function card(call) {
  const url = `/api/calls/${call.key}`;
  const working = call.status === "working";
  const rows = [["Kind", boot.kinds[call.kind].label],
    ["Mutual aid", call.mutual_aid && (call.aid_to ? `To ${call.aid_to}` : "Yes")], ["Room", !call.address && call.room_label],
    ["Cross streets", call.cross_streets],
    ["Details", call.details]].filter(([, value]) => value);
  const list = el("dl");
  for (const [name, value] of rows) {
    list.append(el("dt", { textContent: name }), el("dd", { textContent: value }));
  }
  const done = call.status === "done";
  const level = boot.kinds[call.kind].group === "Medical" ? call.severity : call.alarm_type;
  const corrected = Object.keys(call.corrected).length > 0;
  return el("article", { id: `call-${call.key}`,
    className: level && level !== boot.no_emd ? `card severe ${levelClass(level)}` : "card" },
    el("div", { className: "band" },
      el("div", { className: "muted" },
        el("span", { textContent: when(call.paged_at) + pageNumber(call) }),
        level && el("strong", { className: "badge", textContent: level })),
      el("h2", { textContent: working ? "Working on it…" : call.title || "Fire page" })),
    done && mapRow(call),
    call.address_heard && el("p", { className: "warn",
      textContent: `Heard "${call.address_heard}". Matched by sound to a road nearby.` }),
    repeatPatient(call),
    doubts(call),
    done && ["high", "watch"].includes(call.risk) && el("p", { className: `risk ${call.risk}` }, risks[call.risk],
      el("span", { className: "muted", textContent: ` ${call.risk_reason}` })),
    (done || corrected) && list,
    call.error && el("p", { className: "error", textContent: call.error }),
    call.audio && el("audio", { controls: true, preload: "none",
      src: `${boot.base}${url}/audio` }),
    call.transcript && el("details", { open: !call.nature },
      el("summary", { textContent: "Transcript" }), el("p", { textContent: call.transcript })),
    call.needs.length > 0 && el("div", { className: "warn" },
      ...call.needs.map((need) => el("div", { textContent: boot.needs[need] }))),
    !working && el("div", { className: "row" },
      link(call.needs.length ? "Help with this" : "Correct", () => open(call.key),
        call.needs.length ? "strong" : ""),
      call.status === "failed" && act("Try again", () => api(`${url}/retry`, {})),
      act("Delete", () => api(`${url}/delete`, {}), "delete")),
    ...repeatsOf(call).map((repeat) => el("details",
      { className: "repeat", open: repeat.needs.length > 0 },
      el("summary", { textContent: `Paged again: ${when(repeat.paged_at)}${pageNumber(repeat)}` }),
      card(repeat))));
}

const HALF_DAY = 12 * 3600 * 1000;

function repeatChoice(call) {
  if (repeatsOf(call).length) return "";
  const near = data.calls.filter((other) => other.key !== call.key && !other.repeat_of
    && (other.key === call.repeat_of
      || Math.abs(new Date(other.paged_at) - new Date(call.paged_at)) < HALF_DAY));
  if (!near.length) return "";
  const select = el("select", { name: "repeat_of" },
    el("option", { value: "", textContent: "A call of its own" }),
    ...near.map((other) => el("option", { value: other.key, textContent:
      `Repeat of ${when(other.paged_at)}: ${other.title || boot.kinds[other.kind].label}` })));
  select.value = call.repeat_of;
  return el("label", { textContent: "This page is" }, select);
}

/* One call on a page of its own, with its recording on top */

/** A box for mutual aid, then which department: from the list or typed. */
function aidChoice(call, changed) {
  const OTHER = "\n"; // no department can be called this
  const box = el("input", { type: "checkbox", name: "mutual_aid", checked: call.mutual_aid });
  const typed = el("input", { name: "aid_to", value: call.aid_to, autocomplete: "off",
    maxLength: 100 });
  const list = el("select", {},
    el("option", { value: "", textContent: "Not set" }),
    ...data.departments.map((name) => el("option", { value: name, textContent: name })),
    el("option", { value: OTHER, textContent: "Not in this list…" }));
  const other = el("label", { textContent: "Name of the department" }, typed);
  const which = el("label", { textContent: "Mutual aid to" }, list);
  const show = () => {
    list.value = typed.value;
    if (list.selectedIndex < 0) list.value = OTHER;
    which.hidden = !box.checked;
    other.hidden = !box.checked || list.value !== OTHER;
  };
  box.onchange = show;
  list.onchange = () => {
    const own = list.value === OTHER;
    typed.value = own ? "" : list.value;
    other.hidden = !own;
    if (own) typed.focus();
    changed();
  };
  show();
  return { show, node: el("div", { className: "aid" },
    el("label", { className: "check" }, box, "Mutual aid"), which, other) };
}

const levelClass = (level) => level.toLowerCase().replace(" ", "-");

/** All levels in one row, and `none` as a box below. Tapping the chosen one again clears it. */
function levelBar(call, name, legend, values, none, ask) {
  let chosen = call[name];
  const choice = (type, value) => {
    const input = el("input", { type, name, value, checked: value === chosen });
    input.onclick = () => {
      // The form's own state may have changed since, from a kept draft.
      chosen = input.dataset.was === "1" ? "" : value;
      // A box and the levels don't clear each other by themselves.
      for (const other of inputs) other.checked = other.value === chosen;
      remember();
      input.dispatchEvent(new Event("input", { bubbles: true }));
    };
    return input;
  };
  const inputs = values.map((value) => choice("radio", value));
  const bar = el("div", { className: "levels" }, ...inputs.map((input) =>
    el("label", { className: `level ${levelClass(input.value)}` }, input,
      el("span", { textContent: input.value }))));
  if (none) inputs.push(choice("checkbox", none.value));
  const remember = () => {
    for (const input of inputs) input.dataset.was = input.checked ? "1" : "";
  };
  remember();
  bar.addEventListener("restored", remember);
  return el("fieldset", { className: ask ? "asked" : "" },
    el("legend", { textContent: legend }), ask && el("span", { className: "ask", textContent: ask }), bar,
    none && el("label", { className: "check" }, inputs.at(-1), none.label));
}

function correctPage(call) {
  const asks = new Set(call.needs);
  // A question from the app sits right above the field that answers it.
  const label = (text, need, ...kids) => el("label",
    { className: asks.has(need) ? "asked" : "" },
    asks.has(need) ? el("span", { className: "ask", textContent: boot.needs[need] }) : "",
    text, ...kids);
  const field = (text, name, { tag = "input", need = name, ...rest } = {}) => label(text, need,
    el(tag, { name, value: call[name], autocomplete: "off", ...rest }));
  const kind = el("select", { name: "kind" }, ...Object.entries(boot.kinds)
    .map(([value, { label: textContent }]) => el("option", { value, textContent })));
  kind.value = call.kind;
  const bars = {
    severity: levelBar(call, "severity", "Severity", boot.severities,
      { value: boot.no_emd, label: "Uncoded / No EMD" },
      asks.has("severity") && boot.needs.severity),
    alarm_type: levelBar(call, "alarm_type", "Type", boot.alarm_types),
  };
  // A medical call's nature is an MPDS card. The list writes into the text field.
  const nature = field("Nature", "nature");
  const cards = el("select");
  const age = field("Age", "age", { placeholder: "83, or 6 months" });
  const natureCard = label("Nature (MPDS card)", "nature", cards);
  const showKind = () => {
    const medical = boot.kinds[kind.value].group === "Medical";
    bars.severity.hidden = age.hidden = !medical;
    bars.alarm_type.hidden = medical;
    nature.hidden = kind.value === "medical";
    natureCard.hidden = !nature.hidden;
    const now = nature.querySelector("input").value;
    const own = now && !boot.cards.some(([, name]) => name === now);
    cards.replaceChildren(
      el("option", { value: own ? now : "", textContent: own ? `${now} (not a card)` : "Not set" }),
      ...boot.cards.map(([number, name]) => el("option",
        { value: name, textContent: `${number} · ${name}` })));
    cards.value = now;
  };
  cards.onchange = () => {
    nature.querySelector("input").value = cards.value;
    keep();
  };
  kind.onchange = showKind;
  showKind();
  const aid = aidChoice(call, () => keep());
  const right = asks.has("address_sure") && el("label", { className: "check" },
    el("input", { type: "checkbox", name: "address_right" }), "Yes, this address is right");
  let point;
  const where = placeFinder(call, {
    address: () => form.elements.address.value.trim(),
    fill: (address) => { form.elements.address.value = address; keep(); },
    pin: (at) => { point = at; keep(); },
    pinned: () => point,
    told: (unknown) => {
      form.querySelector(".primary").textContent = unknown ? "Save without a place" : "Save";
    },
  });
  const unset = "point" in call.corrected
    && link("Use the address instead", () => save({ ...typed(), point: null, reviewed: true }));
  const problem = el("p", { className: "error", role: "alert" });
  const was = (name) => {
    const before = call.corrected[name] ?? (name === "nature" && call.nature_before);
    if (typeof before !== "string" || !before || before === call[name]) return "";
    const back = el("button", { type: "button", textContent: "Put back" });
    back.setAttribute("aria-label", `Put back ${before}`);
    back.onclick = () => {
      form.elements[name].value = before;
      showKind();
      keep();
      back.disabled = true;
      if (name === "address") where.look();
    };
    return el("div", { className: "was" }, el("span",
      { textContent: `Before: ${before}` }), back);
  };
  const draft = JSON.parse(drafts.getItem(call.key) || "null");
  const words = transcriptBox(call, () => keep(), draft?.transcript, (address, before) => {
    const input = form.elements.address;
    if (input.value.trim() !== before) return; // Typed here since, and that wins.
    input.value = address;
    where.look();
  });
  const put = (name, value) => {
    const input = form.elements[name];
    if (name in bars) {
      for (const level of input) level.checked = level.value === value;
      bars[name].querySelector(".levels").dispatchEvent(new Event("restored"));
    } else if (input?.type === "checkbox") input.checked = value;
    else if (input) input.value = value;
  };
  const form = el("form", { className: "card" },
    boot.sorts && call.transcript && sortOut(call, {
      value: (name) => {
        if (name === "transcript") return words.now();
        if (name in bars) return [...form.elements[name]].find((level) => level.checked)?.value ?? "";
        return form.elements[name].value.trim();
      },
      put: (name, value) => {
        if (name === "transcript") words.write(value);
        else put(name, value);
        showKind();
        keep();
        if (name === "address") where.look();
      },
    }),
    words.node,
    suggest(field("Business or building", "business"), (place) => choose(place)), was("business"),
    suggest(field("Address", "address",
      { need: asks.has("address") ? "address" : "address_sure" }), (place) => choose(place)),
    was("address"), right, where.node, unset, field("Room", "room", { placeholder: "29, or Apt 4", maxLength: 20 }),
    was("room"), label("Kind", "kind", kind), nature, natureCard, was("nature"),
    age, was("age"), ...Object.values(bars), aid.node,
    field("Details", "details", { tag: "textarea", rows: 3 }), was("details"),
    field("Cross streets", "cross_streets"), was("cross_streets"),
    field("Still unsure about", "unsure", { tag: "textarea", rows: 2 }), was("unsure"),
    field("Date and time", "paged_at", { type: "datetime-local", step: 1, required: true }),
    field("Page number that day", "page_number", { inputMode: "numeric", maxLength: 3,
      value: call.page_number || "" }),
    repeatChoice(call), problem,
    el("div", { className: "row" },
      el("button", { className: "primary", textContent: "Save" }),
      asks.size > 0 && el("button", { type: "button", id: "cant", textContent: "I can't tell" })));
  const save = async (body) => {
    form.classList.add("busy");
    try {
      const checked = where.unknown() ? [...new Set([...call.needs, "place"])] : call.needs;
      const saved = await api(`/api/calls/${call.key}/correct`, { ...body, checked });
      forget(call.key);
      if (saved.needs.includes("place")) {
        // An address fixed in the text box is only looked up now.
        await refresh(true, false);
        showPage();
      } else await finish(call);
    } catch (err) {
      problem.textContent = err.message;
      form.classList.remove("busy");
    }
  };
  const typed = () => {
    const body = Object.fromEntries(new FormData(form));
    body.address_right = "address_right" in body;
    for (const name of Object.keys(bars)) body[name] ??= "";
    body.mutual_aid = "mutual_aid" in body;
    if (point) body.point = point;
    return body;
  };
  // A name brings its address, and an address its name. Picking one confirms it.
  const choose = ({ name, address }) => {
    if (name) form.elements.business.value = name;
    form.elements.address.value = address;
    if (right) form.elements.address_right.checked = true;
    keep();
    where.look();
  };
  // Pressing Save leaves the address, and the answer can come before the finger is up.
  // Only a press on "Save without a place" means that.
  let surprised = false;
  form.querySelector(".primary").onpointerdown = () => {
    surprised = !where.unknown() || form.elements.address.value.trim() !== where.asked();
  };
  form.onsubmit = async (event) => {
    event.preventDefault();
    form.classList.add("busy");
    const go = await where.settled() && !(surprised && where.unknown());
    surprised = false;
    form.classList.remove("busy");
    if (go) save({ ...typed(), reviewed: true });
  };
  const cant = form.querySelector("#cant");
  // Whatever was typed is still saved; only the question goes away.
  if (cant) cant.onclick = () => save({ ...typed(), address_right: false });
  const keep = () => drafts.setItem(call.key, JSON.stringify(typed()));
  form.addEventListener("input", keep);
  let restored = "";
  if (draft) {
    for (const [name, value] of Object.entries(draft)) put(name, value);
    point = draft.point;
    showKind();
    aid.show();
    const discard = el("button", { type: "button", textContent: "Discard it" });
    discard.onclick = () => { forget(call.key); showPage(); };
    restored = el("div", { className: "warn" },
      el("p", { textContent: "This is your draft from before. It isn't saved yet." }), discard);
  }
  form.elements.address.addEventListener("change", () => where.look());
  requestAnimationFrame(() => where.draw());
  const back = el("button", { type: "button", textContent: "‹ Calls" });
  back.onclick = leave;
  const note = justSaved && el("p", { className: "saved", role: "status", textContent:
    `Saved ${justSaved}. This is the next page that needs help.` });
  justSaved = "";
  return [helping && progress(call), back, note,
    el("h1", { textContent: asks.size ? "Help with this call" : "Correct this call" }),
    el("p", { className: "muted", textContent: when(call.paged_at) + pageNumber(call) }),
    call.audio
      ? el("div", { className: "listen" }, el("audio", { controls: true, preload: "auto",
        src: `${boot.base}/api/calls/${call.key}/audio` }))
      : el("p", { className: "muted", textContent: "The recording isn't kept any more." }),
    doubts(call),
    call.address_heard && el("p", { className: "warn",
      textContent: `Heard "${call.address_heard}". Matched by sound to a road nearby.` }),
    restored, form].filter(Boolean);
}

const sortedFields = {
  transcript: "Transcript", business: "Business or building", address: "Address", room: "Room",
  kind: "Kind", nature: "Nature", age: "Age", severity: "Severity", alarm_type: "Type",
  details: "Details", cross_streets: "Cross streets", unsure: "Still unsure about",
};

/** What was typed on the page and isn't saved, for the AI to go by. */
const typedIn = (call, values) => Object.fromEntries(Object.keys(sortedFields)
  .filter((name) => name !== "transcript" && typeof values[name] === "string"
    && values[name].trim() !== (call[name] || "").trim())
  .map((name) => [name, values[name].trim()]));

// What the AI said about a page is kept, like a draft, until the page is saved.
const answerKey = (key) => `answer-${key}`;
const asked = new Map(); // answers on their way, by call
let asking = null; // { done, total } while it goes through every waiting page
let askFailed = "";

function answerFor(call) {
  const kept = JSON.parse(drafts.getItem(answerKey(call.key)) || "null");
  return kept?.of === call.transcript ? kept.answer : null;
}

function askAI(call, typed) {
  const answer = api(`/api/calls/${call.key}/sort_out`, { typed }).then((found) => {
    drafts.setItem(answerKey(call.key), JSON.stringify({ of: call.transcript, answer: found }));
    return found;
  }).finally(() => asked.delete(call.key));
  asked.set(call.key, answer);
  return answer;
}

function forget(key) {
  drafts.removeItem(key);
  drafts.removeItem(answerKey(key));
}

/** Has the AI look at every waiting page. Each answer fills in its page when that is opened. */
async function askAll(calls) {
  const queue = [...calls];
  const draw = () => { if (!editing) $("help").replaceChildren(helpBanner()); };
  let failed = 0;
  let why = "";
  asking = { done: 0, total: calls.length };
  draw();
  const next = async () => {
    for (let call = queue.shift(); call; call = queue.shift()) {
      const draft = JSON.parse(drafts.getItem(call.key) || "{}");
      // Saved or asked about on its own page in the meantime.
      const now = data.calls.find((other) => other.key === call.key);
      try {
        if (now?.needs.length && !answerFor(now)) {
          await (asked.get(call.key) || askAI(now, typedIn(now, draft)));
        }
      } catch (err) {
        failed += 1;
        why = err.message;
      }
      asking.done += 1;
      draw();
    }
  };
  await Promise.all([next(), next(), next()]);
  asking = null;
  askFailed = failed ? `${failed} of ${calls.length} didn't work. ${why}` : "";
  draw();
}

/** Has the AI fill the form in as a draft. What was set by hand is only offered a change. */
function sortOut(call, { value, put }) {
  const button = el("button", { type: "button", textContent: "Ask AI to sort it out" });
  const hears = boot.sorts === "listen" && call.audio;
  const note = el("p", { className: "muted", textContent: hears
    ? "It listens to the recording, knowing what the app found first."
    : "It reads the transcript. It can't hear the recording." });
  const status = el("p", { className: "muted" });
  status.setAttribute("role", "status");
  const problem = el("p", { className: "error", role: "alert" });
  const list = el("div", { className: "sorted" });
  const show = (name, text) => (name === "kind" ? boot.kinds[text]?.label : text) || "Blank";
  const suggestion = (name, before, after, mine) => {
    let use = !mine;
    const swap = el("button", { type: "button" });
    const now = el("span");
    const other = el("span", { className: "muted" });
    const draw = () => {
      swap.textContent = use ? "Put back" : "Use";
      swap.setAttribute("aria-label", `${swap.textContent}: ${sortedFields[name]}`);
      now.textContent = use && name === "transcript" ? "Rewritten below" : show(name, after);
      other.textContent = use ? (before ? `Before: ${show(name, before)}` : "It was blank.")
        : mine ? "Not used, because you set this one." : "Not used.";
    };
    swap.onclick = () => {
      use = !use;
      put(name, use ? after : before);
      draw();
    };
    draw();
    return el("div", { className: "sort" }, el("div", {},
      el("span", { className: "muted", textContent: sortedFields[name] }),
      now, other), swap);
  };
  const fillIn = async (ask) => {
    const start = Object.fromEntries(Object.keys(sortedFields).map((name) => [name, value(name)]));
    const typed = typedIn(call, start);
    button.disabled = true;
    problem.textContent = "";
    list.replaceChildren();
    status.textContent = hears ? "Listening. This can take half a minute…" : "Reading. This can take half a minute…";
    try {
      const { found, guesses, heard } = await ask(typed);
      if (!button.isConnected) return;
      const rows = Object.keys(sortedFields).filter((name) => name in found
        && found[name] !== value(name)).map((name) => {
        const before = value(name);
        // Also what was typed while it was working.
        const mine = before !== start[name] || name in typed || name in call.corrected;
        if (!mine) put(name, found[name]);
        return suggestion(name, before, found[name], mine);
      });
      const changes = Object.keys(found).some((name) => found[name] !== (call[name] || ""));
      status.textContent = rows.length || changes
        ? "Filled in below as a draft. Check it, then press Save."
        : "It found nothing to change.";
      note.textContent = heard ? "It listened to the recording."
        : "It only read the transcript, so check by listening.";
      list.replaceChildren(...(guesses ? [el("p", { className: "warn", textContent: guesses })] : []), ...rows);
    } catch (err) {
      status.textContent = "";
      problem.textContent = err.message;
    }
    button.disabled = false;
  };
  button.onclick = () => fillIn((typed) => askAI(call, typed));
  const ready = asked.get(call.key) || answerFor(call);
  // Once the form is on the page, with any draft in it.
  if (ready) requestAnimationFrame(() => button.isConnected && fillIn(() => ready));
  return el("div", { className: "sorter" }, button, note, status, problem, list);
}

/** The map under the address: looks an address up as soon as it's typed. */
function placeFinder(call, { address, fill, pin, pinned, told }) {
  const status = el("p", { className: "spot" });
  status.setAttribute("role", "status");
  const closest = el("div", { className: "closest" });
  const spot = el("div", { className: "pick" });
  const hint = el("p", { className: "muted", textContent: "Tap the map to set the place yourself." });
  let map;
  let mark;
  let asked = call.address; // What the shown answer is about.
  let unknown = false; // The page says that this address isn't on the map.
  let latest = 0;
  let running = null;

  const away = (miles) => (miles === null ? "" : `, ${miles.toFixed(1)} miles from home`);
  const say = (text, state = "") => {
    status.textContent = text;
    status.className = `spot ${state}`;
  };
  const show = (at) => {
    if (!map) return;
    if (at) {
      mark.setLatLng(at).addTo(map);
      map.setView(at, Math.max(map.getZoom(), 14));
    } else mark.remove();
  };
  const settle = (lost) => { unknown = lost; told(lost); };
  const place = (at, text) => {
    pin(at);
    show(at);
    closest.replaceChildren();
    say(text, "found");
    settle(false);
  };
  const answer = ({ found, failed, off, closest: near }) => {
    settle(!found && !off);
    pin(undefined);
    show(found?.point);
    if (found) say(`On the map${away(found.miles)}`, "found");
    else if (off) say("");
    else if (failed) say("The address lookup can't be reached now. Tap the map, or save and try later.", "lost");
    else {
      say(near.filter(({ same }) => same).length > 1 ? "This address could be more than one place:"
        : near.length ? "This address isn't on the map. Closest matches:"
        : "This address isn't on the map, and nothing close to it is.", "lost");
    }
    closest.replaceChildren(...near.map((one) => {
      const button = el("button", { type: "button" },
        el("strong", { textContent: one.same ? one.address : `Near ${one.address}` }),
        el("span", { className: "muted", textContent: one.same
          ? `Use this address${away(one.miles)}` : `Use this spot, keep the address${away(one.miles)}` }));
      button.onclick = () => {
        // Another house is only a landmark: the address stays as typed.
        if (one.same) {
          fill(one.address);
          asked = one.address;
        }
        place(one.point, `Set to ${one.same ? "" : "near "}${one.address}`);
      };
      return button;
    }));
  };
  const look = () => {
    const text = address();
    if (text === asked && (running || status.textContent)) return running;
    asked = text;
    settle(false);
    const mine = ++latest;
    closest.replaceChildren();
    if (!text) {
      running = null;
      say("");
      show(pinned());
      return null;
    }
    say("Looking it up…");
    running = api(`/api/calls/${call.key}/look_up`, { address: text })
      .then((got) => { if (mine === latest) answer(got); })
      .catch((err) => { if (mine === latest) say(err.message, "lost"); })
      .finally(() => { if (mine === latest) running = null; });
    return running;
  };
  const draw = () => {
    if (!spot.isConnected) return;
    const placed = pinned() || (call.latitude !== null && [call.latitude, call.longitude]);
    map = base(spot, placed || data.home);
    mark = L.circleMarker(placed || data.home || [0, 0], { radius: 9, color: "#c62828" });
    if (placed) mark.addTo(map);
    map.on("click", ({ latlng }) => {
      const { lat, lng } = latlng.wrap();
      latest += 1;
      running = null;
      asked = address();
      place([lat, lng], "Set on the map by you");
    });
    if (pinned()) say("Set on the map by you", "found");
    else if (address() !== call.address || (!placed && address())) look();
    else if (placed) say("point" in call.corrected ? "Set on the map by you" : `On the map${away(call.miles)}`, "found");
  };
  /** Before saving: whether the page has shown where the address is, or that it isn't known. */
  const settled = async () => {
    if (address() === asked && !running) return true;
    await look();
    status.scrollIntoView({ block: "center" });
    if (unknown) return false;
    // Long enough to see it before the page closes.
    await new Promise((done) => { setTimeout(done, 1200); });
    return true;
  };
  return { node: el("div", { className: "where" }, status, closest, spot, hint),
    look, draw, settled, unknown: () => unknown, asked: () => asked };
}

/** The transcript, each word tappable. `open` is a draft typed in the text box, if any. */
function transcriptBox(call, changed, open, moved) {
  const text = el("p", { className: "words" });
  const status = el("span", { className: "muted" });
  status.setAttribute("role", "status");
  const problem = el("p", { className: "error", role: "alert" });
  const reset = link("Reset", () => post({ reset: true }, "The app's transcript is back."));
  const box = el("textarea", { rows: 6, autocomplete: "off" });
  box.setAttribute("aria-label", "Transcript");
  const swapView = link("", () => { typing(!box.name); changed(); });
  const key = el("div", { className: "word-key" }, "Certain",
    el("span", { className: "app", textContent: "Corrected by the app" }),
    el("span", { className: "help", textContent: "Needs help" }));
  const hint = el("p", { className: "muted" });
  let words = [];
  let times = []; // When each word was said, fetched ahead: iOS only plays within a tap.
  let from = -1; // The words being fixed, while the editor is open.
  let to = -1;

  // The box only counts when it's used, so it can't bring back older text.
  const typing = (on) => {
    box.name = on ? "transcript" : "";
    box.hidden = !on;
    text.hidden = key.hidden = on;
    if (!on) box.value = call.transcript;
    swapView.textContent = on ? "Back to tapping words" : "Edit as text";
    hint.textContent = on ? "Going back drops what you typed here."
      : "Tap any word to fix it. Each fix is saved right away.";
  };
  const show = (answer) => {
    words = answer.words;
    call.transcript = answer.transcript;
    reset.hidden = !answer.edited;
    if (!box.name) box.value = call.transcript;
    from = to = -1;
    draw();
    times = [];
    if (call.audio) {
      const now = words;
      api(`/api/calls/${call.key}/times`)
        .then((found) => { if (now === words) times = found; }).catch(() => {});
    }
  };
  const post = async (body, done) => {
    text.classList.add("busy");
    problem.textContent = "";
    try {
      const answer = await api(`/api/calls/${call.key}/words`, body);
      show(answer);
      status.textContent = done;
      if (answer.address !== call.address) {
        const before = call.address;
        call.address = answer.address;
        status.textContent = `${done} The address is now ${answer.address}.`;
        moved(answer.address, before);
      }
    } catch (err) { problem.textContent = err.message; }
    text.classList.remove("busy");
  };
  const reading = (list, part) => list.map((word) => word[part]).filter(Boolean).join(" ");
  const draw = () => {
    const nodes = [];
    words.forEach((word, i) => {
      if (i > from && i < to) return;
      const some = i === from ? words.slice(from, to) : [word];
      const states = { app: "corrected by the app", help: "needs help" };
      const gone = !word.text;
      const node = el("span", { tabIndex: 0,
        className: ["word", gone ? "gone" : word.state, i === from && "open"].filter(Boolean).join(" "),
        textContent: reading(some, "text") || word.heard });
      node.setAttribute("role", "button");
      node.setAttribute("aria-expanded", String(i === from));
      const state = gone ? "removed" : states[word.state];
      if (state) node.setAttribute("aria-label", `${node.textContent}, ${state}`);
      node.onclick = () => {
        [from, to] = i === from ? [-1, -1] : [i, i + 1];
        draw();
      };
      node.onkeydown = (event) => {
        if (event.key !== "Enter" && event.key !== " ") return;
        event.preventDefault();
        node.click();
      };
      nodes.push(node, " ");
      if (i === from) nodes.push(editor(some));
    });
    text.replaceChildren(...nodes);
  };
  const editor = (some) => {
    const was = reading(some, "text");
    const heard = reading(some, "heard");
    const fix = (value, done) => post({ start: from, end: to, was, text: value }, done);
    const bare = was.replace(/[.,;:!?]+$/, "");
    const input = el("input", { value: bare, autocomplete: "off", maxLength: 500 });
    input.setAttribute("aria-label", "What was said");
    const use = () => {
      const value = input.value.trim();
      if (!value) fix("", "Removed.");
      else fix(value === bare ? was : value, "Saved.");
    };
    // It sits inside the call's form, which Enter must not save.
    input.onkeydown = (event) => {
      if (event.key !== "Enter") return;
      event.preventDefault();
      use();
    };
    input.oninput = (event) => event.stopPropagation();
    const button = (textContent, onclick, more = {}) =>
      el("button", { type: "button", textContent, onclick, ...more });
    const widen = (a, b) => () => { from += a; to += b; draw(); };
    const options = [...new Set(some.length === 1 ? some[0].options : [])];
    return el("span", { className: "fix" },
      heard !== was && el("span", { className: "heard", textContent: heard
        ? `Heard: ${heard}` : "Added by you" }),
      options.length > 0 && el("span", { className: "row" },
        ...options.map((option) => button(option, () => fix(option, "Saved."), { className: "option" }))),
      input,
      el("span", { className: "row" },
        button("Save", use, { className: "primary" }),
        some.some((word) => word.state === "help" || word.state === "app")
          && button("It's right", () => fix(was, "Marked as right.")),
        heard && heard !== was && button("Undo", () => fix(heard, "Back to what was heard.")),
        was && button("Remove", () => fix("", "Removed."))),
      el("span", { className: "row" },
        call.audio && button("Play near here", () => playNear(words, times, from)),
        from > 0 && button("+ Word before", widen(-1, 0)),
        to < words.length && button("+ Word after", widen(0, 1))));
  };
  typing(open !== undefined);
  box.value = open ?? call.transcript;
  api(`/api/calls/${call.key}/words`).then(show).catch((err) => {
    typing(true);
    problem.textContent = err.message;
  });
  const node = el("div", { className: "transcript" },
    el("div", { className: "row title" }, el("strong", { textContent: "Transcript" }), status),
    key, text, box, problem, hint, el("div", { className: "row" }, swapView, reset));
  return {
    node,
    now: () => (box.name ? box.value : call.transcript),
    write: (value) => {
      typing(value !== call.transcript);
      box.value = value;
      changed();
    },
  };
}

const LEAD_IN = 1.5; // seconds

/** Start a little before the word. Without times, its place in the text stands in for them. */
function playNear(words, times, index) {
  const audio = document.querySelector(".listen audio");
  const length = (list) => list.reduce((sum, word) => sum + word.heard.length + 1, 0);
  const start = () => {
    const at = times[index] ?? audio.duration * length(words.slice(0, index)) / length(words);
    audio.currentTime = Math.max(0, at - LEAD_IN);
    audio.play().catch(() => {});
  };
  if (audio.readyState) start();
  else {
    audio.addEventListener("loadedmetadata", start, { once: true });
    audio.load();
  }
}

/** One segment per call in this round: done, this one, still to come. */
function progress(call) {
  const waiting = data.calls.filter((other) => other.needs.length || other.key === call.key);
  const total = helped + waiting.length;
  const text = `Call ${helped + 1} of ${total}`;
  const bar = el("div", { className: "segments" }, ...Array.from({ length: total }, (_, i) =>
    el("i", { className: i < helped ? "past" : i === helped ? "now" : "" })));
  bar.setAttribute("role", "progressbar");
  bar.setAttribute("aria-label", "Calls checked");
  bar.setAttribute("aria-valuemax", total);
  bar.setAttribute("aria-valuenow", helped);
  bar.setAttribute("aria-valuetext", text);
  return el("div", { className: "progress" }, bar, el("span", { textContent: text }));
}

/** Known businesses and addresses under a field, narrowed down while typing. */
function suggest(label, choose) {
  const input = label.querySelector("input");
  const list = el("div", { className: "suggestions", hidden: true });
  list.setAttribute("role", "group");
  list.setAttribute("aria-label", "Suggestions");
  const words = (text) => text.toLowerCase().replace(/[^a-z0-9 ]/g, "").split(" ").filter(Boolean);
  const show = () => {
    const typed = words(input.value);
    // On an empty field, only what past calls had.
    const fits = places.filter(({ name, address, calls }) => {
      if (input.name === "business" && !name) return false;
      const all = words(`${name} ${address}`);
      return typed.length ? typed.every((word) => all.some((w) => w.startsWith(word))) : calls;
    }).slice(0, 6);
    list.replaceChildren(...fits.map((place) => link("", () => {
      choose(place);
      list.hidden = true;
    })));
    fits.forEach(({ name, address }, i) => list.children[i].append(
      el("strong", { textContent: name || address }),
      name && el("span", { className: "muted", textContent: address })));
    list.hidden = !fits.length;
  };
  input.addEventListener("focus", show);
  input.addEventListener("input", show);
  // A tap on a suggestion must not close the list before it counts.
  list.addEventListener("pointerdown", (event) => event.preventDefault());
  const box = el("div", { className: "suggest" }, label, list);
  box.addEventListener("focusout", (event) => {
    if (!box.contains(event.relatedTarget)) list.hidden = true;
  });
  box.addEventListener("keydown", (event) => {
    if (event.key === "Escape") list.hidden = true;
  });
  return box;
}

const HASH = "#correct-";
// Typing survives a reload or a wrong tap until it is saved.
const drafts = sessionStorage;
let places = [];
let justSaved = "";
// Going through every page that needs help, also after a reload.
let helping = drafts.getItem("helping") === "1";
let helped = Number(drafts.getItem("helped")); // calls finished in this round

function setHelping(on) {
  helping = on;
  drafts.setItem("helping", on ? "1" : "");
  setHelped(0);
}

function setHelped(count) {
  helped = count;
  drafts.setItem("helped", count);
}

function open(key, help = false) {
  setHelping(help);
  location.hash = HASH + key;
}

/** Straight to the list. history.back() could be slow, or leave the app, in a frame. */
function leave() {
  setHelping(false);
  history.replaceState(null, "", location.pathname + location.search);
  route();
}

/** After saving: the next page that needs help, or the top of the list. */
async function finish(saved) {
  await refresh(true, false);
  const next = helping && data.calls.find((call) => call.needs.length);
  if (!next) {
    leave();
    // Done, so the top of the list; only leaving without saving keeps the place.
    scrollTo(0, 0);
    return;
  }
  // A save can raise another question about the same call, which isn't done then.
  if (next.key !== saved.key) setHelped(helped + 1);
  history.replaceState(null, "", HASH + next.key);
  editing = next.key;
  justSaved = saved.page_number ? `page ${saved.page_number}` : when(saved.paged_at);
  showPage();
}

function route() {
  const key = location.hash.startsWith(HASH) ? location.hash.slice(HASH.length) : null;
  if (key === editing) return;
  const last = editing;
  editing = key;
  showPage();
  if (!editing) document.getElementById(`call-${last}`)?.scrollIntoView({ block: "center" });
}
window.addEventListener("hashchange", route);

/* History */

function base(node, center) {
  const map = L.map(node).setView(center || [39.8, -98.6], center ? 12 : 4);
  L.tileLayer("https://tile.openstreetmap.org/{z}/{x}/{y}.png", {
    maxZoom: 19, referrerPolicy: "strict-origin-when-cross-origin",
    attribution: '&copy; <a href="https://www.openstreetmap.org/copyright"'
      + ' target="_blank" rel="noopener">OpenStreetMap</a>',
  }).addTo(map);
  return map;
}

let hist = null;
const month = (date) => date.getFullYear() * 12 + date.getMonth();
const groupOf = (call) => boot.kinds[call.kind].group;

const NO_TYPE = "No type set";

/** The filter's choices are a kind's group, or the type of a call that isn't medical. */
function fitsFilter(call, choice) {
  const group = groupOf(call);
  if (boot.groups.includes(choice)) return group === choice;
  return group !== "Medical" && (call.alarm_type || NO_TYPE) === choice;
}

function selection() {
  const span = Number($("period").value);
  const now = month(new Date());
  return data.calls.filter((call) => call.status === "done" && !call.repeat_of
    && (!span || month(new Date(call.paged_at)) > now - span)
    && (!$("group").value || fitsFilter(call, $("group").value)));
}

function drawHistory() {
  if ($("tab-history").hidden) {
    // The heat layer can't redraw at zero size, so it goes while out of sight.
    if (hist) hist.layer.clearLayers();
    return;
  }
  const calls = selection();
  if (!hist) {
    hist = { map: base($("map"), data.home), layer: L.layerGroup() };
    hist.layer.addTo(hist.map);
  }
  hist.layer.clearLayers();
  const placed = calls.filter((call) => call.latitude !== null);
  if (data.home) {
    L.circleMarker(data.home, { radius: 8, color: "#fff", weight: 2, fillColor: "#0e3d7e",
      fillOpacity: 1 }).bindTooltip("Home").addTo(hist.layer);
  }
  if (placed.length) {
    L.heatLayer(placed.map((c) => [c.latitude, c.longitude, 1]), {
      radius: 28, blur: 20, minOpacity: 0.35, maxZoom: 11,
      gradient: { 0.2: "#fbb48d", 0.5: "#f47230", 0.8: "#b8430b", 1: "#7a2a04" },
    }).addTo(hist.layer);
  }
  for (const call of placed) {
    const title = call.title || boot.kinds[call.kind].label;
    L.circleMarker([call.latitude, call.longitude], { radius: 5, color: "#fff", weight: 2,
      fillColor: "#7a2a04", fillOpacity: 1 })
      .bindPopup(el("div", {}, el("strong", { textContent: title }), el("br"),
        `${when(call.paged_at)}`, el("br"), call.address)).addTo(hist.layer);
  }
  hist.map.invalidateSize();
  const missing = calls.length - placed.length;
  $("placed").textContent = calls.length
    ? `${placed.length} of ${calls.length} calls on the map.`
      + (missing ? " Correct a call to place the rest." : "")
    : "No calls in this period.";
  drawCharts(calls);
}

const NS = "http://www.w3.org/2000/svg";
const draw = (tag, attrs, text) => {
  const node = document.createElementNS(NS, tag);
  for (const [name, value] of Object.entries(attrs)) node.setAttribute(name, value);
  if (text !== undefined) node.textContent = text;
  return node;
};

const DAYS = Array.from({ length: 7 }, (_, day) =>
  new Date(2023, 0, 1 + day).toLocaleString([], { weekday: "long" }));
const hourName = (hour) => new Date(2023, 0, 1, hour).toLocaleString([], { hour: "numeric" });

function drawCharts(calls) {
  const totals = boot.groups.map((name) => calls.filter((call) => groupOf(call) === name).length);
  const used = boot.groups.map((_, g) => g).filter((g) => totals[g]);
  $("key").replaceChildren(...used.map((g) => {
    const swatch = el("i");
    swatch.style.background = `var(--g${g})`;
    return el("span", {}, swatch, boot.groups[g]);
  }));
  $("counts").replaceChildren(...used.map((g) => el("tr", {},
    el("th", { textContent: boot.groups[g] }), el("td", { textContent: totals[g] }))));
  $("few").textContent = calls.length && calls.length < 20
    ? `Only ${calls.length} call${calls.length === 1 ? "" : "s"} here, so a pattern may be chance.`
    : "";

  // Pages are saved in the department's own time, wherever this is opened.
  drawChart($("hours"), "Calls by time of day", calls, (call) => new Date(call.paged_at).getHours(),
    Array.from({ length: 24 }, (_, hour) => ({ mark: hour % 6 ? "" : hourName(hour),
      name: `${hourName(hour)} to ${hourName((hour + 1) % 24)}` })));
  drawChart($("weekdays"), "Calls by day of the week", calls,
    (call) => new Date(call.paged_at).getDay(),
    DAYS.map((name) => ({ mark: name.slice(0, 3), name })));

  const last = month(new Date());
  const span = Number($("period").value)
    || last - Math.min(last, ...calls.map((call) => month(new Date(call.paged_at)))) + 1;
  const first = last - span + 1;
  const every = Math.ceil(span / Math.max(1, Math.floor((widthOf($("chart")) - LEFT) / 48)));
  drawChart($("chart"), "Calls by month", calls,
    (call) => month(new Date(call.paged_at)) - first,
    Array.from({ length: span }, (_, i) => {
      const date = new Date(Math.floor((first + i) / 12), (first + i) % 12, 1);
      return { name: date.toLocaleString([], { month: "long", year: "numeric" }),
        mark: i % every === (span - 1) % every ? date.toLocaleString([], span > 12
          ? { month: "short", year: "2-digit" } : { month: "short" }) : "" };
    }));
}

const LEFT = 26;
const widthOf = (node) => node.clientWidth || 320;

/** Bars stacked by kind of call. `slotOf` gives a call's place among `slots`. */
function drawChart(node, label, calls, slotOf, slots) {
  node.replaceChildren();
  if (!calls.length) return;
  const counts = slots.map(() => boot.groups.map(() => 0));
  for (const call of calls) {
    const row = counts[slotOf(call)];
    if (row) row[boot.groups.indexOf(groupOf(call))] += 1;
  }
  const width = widthOf(node);
  const [height, top, bottom] = [200, 18, 24];
  const sums = counts.map((row) => row.reduce((a, b) => a + b, 0));
  const most = Math.max(1, ...sums);
  const step = Math.max(1, Math.ceil(most / 4));
  const ceiling = Math.ceil(most / step) * step;
  const y = (value) => top + (height - top - bottom) * (1 - value / ceiling);
  const slot = (width - LEFT) / slots.length;
  const bar = Math.min(24, slot * 0.7);
  const spoken = slots.map(({ name }, i) => sums[i] && `${name}: ${sums[i]}`).filter(Boolean);
  const svg = draw("svg", { viewBox: `0 0 ${width} ${height}`, height, role: "img",
    "aria-label": `${label}. ${spoken.join(", ")}` });
  for (let value = 0; value <= ceiling; value += step) {
    svg.append(draw("line", { x1: LEFT, x2: width, y1: y(value), y2: y(value),
      stroke: "var(--line)" }),
    draw("text", { x: LEFT - 6, y: y(value) + 4, "text-anchor": "end" }, value));
  }
  const tip = el("div", { className: "tip", hidden: true });
  counts.forEach((row, i) => {
    const x = LEFT + slot * i + (slot - bar) / 2;
    let total = 0;
    row.forEach((count, g) => {
      if (!count) return;
      const [from, to] = [y(total), y(total + count)];
      total += count;
      const free = total === sums[i];
      const tall = Math.max(1, from - to - (total === count ? 0 : 2));
      const r = free ? Math.min(4, tall, bar / 2) : 0;
      svg.append(draw("path", { fill: `var(--g${g})`, d: `M${x} ${to + tall}V${to + r}`
        + `Q${x} ${to} ${x + r} ${to}H${x + bar - r}Q${x + bar} ${to} ${x + bar} ${to + r}`
        + `V${to + tall}Z` }));
    });
    if (slots[i].mark) {
      // A label wider than its slot still starts inside the chart.
      svg.append(draw("text", { x: Math.max(LEFT + 14, x + bar / 2), y: height - 6,
        "text-anchor": "middle" }, slots[i].mark));
    }
    const hit = draw("rect", { x: LEFT + slot * i, y: 0, width: slot, height,
      fill: "transparent" });
    const show = () => {
      tip.textContent = [`${slots[i].name}: ${sums[i]}`,
        ...boot.groups.map((name, g) => row[g] && `${name}: ${row[g]}`).filter(Boolean)]
        .join("\n");
      tip.hidden = false;
      tip.style.left = `${Math.min(x, width - tip.offsetWidth)}px`;
      tip.style.top = "0";
    };
    hit.addEventListener("pointerenter", show);
    hit.addEventListener("click", show);
    hit.addEventListener("pointerleave", () => { tip.hidden = true; });
    svg.append(hit);
  });
  node.append(svg, tip);
}

/* Alerts */

let rules = [];

function checks(label, options, chosen) {
  return el("fieldset", {}, el("legend", { textContent: label }),
    ...Object.entries(options).map(([value, text]) => {
      const box = el("input", { type: "checkbox", checked: chosen.includes(value) });
      box.onchange = () => {
        if (box.checked) chosen.push(value);
        else chosen.splice(chosen.indexOf(value), 1);
      };
      return el("label", { className: "check" }, box, text);
    }));
}

function drawRules() {
  const bind = (label, rule, key, props = {}) => {
    const input = el("input", { value: rule[key] ?? "", autocomplete: "off", ...props });
    input.oninput = () => {
      rule[key] = props.type === "number"
        ? (input.value === "" ? null : Number(input.value)) : input.value;
    };
    return el("label", { textContent: label }, input);
  };
  const kinds = Object.fromEntries(
    Object.entries(boot.kinds).map(([key, { label }]) => [key, label]));
  $("rules").replaceChildren(...rules.map((rule, i) => {
    const level = el("select", {}, ...Object.entries(levels)
      .map(([value, textContent]) => el("option", { value, textContent })));
    level.value = rule.level;
    level.onchange = () => { rule.level = level.value; };
    const own = el("input", { type: "checkbox", checked: rule.not_mutual_aid });
    own.onchange = () => { rule.not_mutual_aid = own.checked; };
    const move = (label, to) => {
      const button = el("button", { type: "button", textContent: label,
        disabled: to < 0 || to >= rules.length });
      button.onclick = () => { rules.splice(to, 0, rules.splice(i, 1)[0]); drawRules(); };
      return button;
    };
    const remove = el("button", { type: "button", className: "delete", textContent: "Remove" });
    remove.onclick = () => { rules.splice(i, 1); drawRules(); };
    return el("div", { className: "card" },
      bind(`Rule ${i + 1}`, rule, "name"),
      el("label", { textContent: "Alert" }, level),
      el("details", {},
        el("summary", { textContent: "When (nothing chosen means any)" }),
        checks("Kind of call", kinds, rule.kinds),
        checks("Type", Object.fromEntries(boot.alarm_types.map((t) => [t, t])), rule.alarm_types),
        el("label", { className: "check" }, own, "Not when it's mutual aid"),
        checks("Risk to home", risks, rule.risks),
        bind("Within this many miles of home", rule, "within_miles",
          { type: "number", min: 0.1, max: 500, step: "any", inputMode: "decimal" }),
        bind("Mentions, for example a unit", rule, "words")),
      el("div", { className: "row" }, move("Up", i - 1), move("Down", i + 1), remove));
  }));
}

const said = (text, className = "") => Object.assign($("rules-said"),
  { textContent: text, className });

$("add-rule").onclick = () => {
  rules.unshift({ name: "New rule", level: "active", kinds: [], risks: [],
    within_miles: null, words: "", alarm_types: [], not_mutual_aid: false });
  drawRules();
};
$("save-rules").onclick = async () => {
  try {
    rules = (await api("/api/rules", { rules })).rules;
    drawRules();
    said("Saved.");
  } catch (err) { said(err.message, "error"); }
};
for (const [level, label] of [["critical", "Send critical test"], ["active", "Send normal test"]]) {
  const button = el("button", { type: "button", textContent: label });
  button.onclick = async () => {
    try { said(`Test sent to ${(await api("/api/test", { level })).sent} phone(s).`); }
    catch (err) { said(err.message, "error"); }
  };
  $("tests").append(button);
}

/* Settings */

const inputs = { audio_days: $("days"), recent_minutes: $("minutes") };

function drawSettings() {
  const { count, bytes, waiting } = data.recordings;
  const size = bytes < 1e6 ? `${Math.ceil(bytes / 1000)} KB` : `${(bytes / 1e6).toFixed(1)} MB`;
  $("space").textContent = !count ? "No recordings are kept right now."
    : `${count} recording${count === 1 ? " uses" : "s use"} ${size}.`
      + (waiting ? ` ${waiting} of them belong${waiting === 1 ? "s" : ""} to calls that need`
        + " your help." : "");
  // What is being typed stays until it's saved.
  if (!$("settings").dataset.typed) {
    for (const [name, input] of Object.entries(inputs)) input.value = data.settings[name] ?? "";
  }
}

function drawMisheard() {
  $("misheard").replaceChildren(...(data.misheard.length ? data.misheard.map((entry) => {
    const remove = el("button", { type: "button", textContent: "Remove" });
    remove.setAttribute("aria-label", `Remove ${entry.heard}, ${entry.meant}`);
    remove.onclick = async () => {
      remove.disabled = true;
      try { data.misheard = (await api("/api/misheard/remove", entry)).misheard; }
      catch { remove.disabled = false; return; }
      drawMisheard();
    };
    return el("li", {}, el("span", {}, `${entry.heard} → `,
      el("strong", { textContent: entry.meant }),
      el("span", { className: "muted", textContent:
        ` ${entry.calls} call${entry.calls === 1 ? "" : "s"}` })), remove);
  }) : [el("li", { className: "muted", textContent: "Nothing yet. Fix a word in a transcript and it shows up here." })]));
}

$("settings").oninput = () => {
  $("settings").dataset.typed = "1";
  $("settings-said").textContent = "";
};
$("settings").onsubmit = async (event) => {
  event.preventDefault();
  const note = (textContent, className = "") => Object.assign($("settings-said"), { textContent, className });
  try {
    data.settings = await api("/api/settings", Object.fromEntries(
      Object.entries(inputs).map(([name, input]) => [name, Number(input.value)])));
    delete $("settings").dataset.typed;
    drawSettings();
    note("Saved.");
  } catch (err) { note(err.message, "error"); }
};

/* Page */

function showPage() {
  const call = data.calls.find((c) => c.key === editing && c.status !== "working");
  $("page").hidden = !call;
  $("home").hidden = Boolean(call);
  if (call) {
    $("page").replaceChildren(...correctPage(call));
    api("/api/places").then((known) => { places = known; }).catch(() => {});
    scrollTo(0, 0);
    return;
  }
  editing = null;
  $("page").replaceChildren();
  $("setup").replaceChildren(data.missing.length
    ? el("p", { className: "warn", textContent: "Not set yet: "
        + data.missing.map((m) => names[m]).join(", ")
        + ". Open the app's Configuration tab." }) : "");
  drawStats();
  $("help").replaceChildren(helpBanner());
  $("calls").replaceChildren(...(data.calls.length ? callList()
    : [el("p", { className: "muted", textContent: "No calls yet." })]));
  drawHistory();
  drawSettings();
  drawMisheard();
}

async function refresh(force = false, redraw = true) {
  let fresh;
  try { fresh = await api("/api/calls"); } catch { return; }
  const now = JSON.stringify(fresh);
  const busy = editing || [...document.querySelectorAll("audio")].some((a) => !a.paused);
  if (!force && (now === shown || busy)) return;
  if (!shown) { rules = fresh.rules; drawRules(); }
  shown = now;
  data = fresh;
  if (redraw) showPage();
}

async function send(path, bodies, raw) {
  $("add").classList.add("busy");
  $("error").textContent = $("added").textContent = "";
  const total = { added: 0, known: 0, unread: new Set() };
  const problems = new Set();
  let lists = 0;
  for (const body of bodies) {
    try {
      const answer = await api(path, body, raw);
      if (answer.unread) {
        lists += 1;
        total.added += answer.added;
        total.known += answer.known;
        answer.unread.forEach((page) => total.unread.add(page));
      } else total.added += 1;
      $("text").value = "";
    } catch (err) { problems.add(err.message); }
  }
  if (lists) $("added").textContent = listNote(total);
  $("error").textContent = [...problems].join(" ");
  $("add").classList.remove("busy");
  await refresh(true);
}

function listNote({ added, known, unread }) {
  const count = (n) => `${n} page${n === 1 ? "" : "s"}`;
  return [added ? `Getting ${count(added)}.` : "No new pages.",
    known && `${count(known)} already in the app.`,
    unread.size && `Not clear in the picture: ${[...unread].join(", ")}.`,
  ].filter(Boolean).join(" ");
}

$("add").onsubmit = (event) => {
  event.preventDefault();
  send("/api/submit", [{ text: $("text").value }]);
};
$("shot").onchange = async () => {
  const files = [...$("shot").files];
  if (files.length) await send("/api/screenshot", files, true);
  $("shot").value = "";
};
for (const button of document.querySelectorAll("nav button")) {
  button.onclick = () => {
    for (const other of document.querySelectorAll("nav button")) {
      const on = other === button;
      if (on) other.setAttribute("aria-current", "page");
      else other.removeAttribute("aria-current");
      $(`tab-${other.dataset.tab}`).hidden = !on;
    }
    drawHistory();
  };
}
const choices = (label, values) => el("optgroup", { label },
  ...values.map((value) => el("option", { value, textContent: value })));
$("group").append(el("option", { value: "Medical", textContent: "Medical" }),
  choices("Not medical, by type", [...boot.alarm_types, NO_TYPE]),
  choices("Not medical, by kind", boot.groups.filter((name) => name !== "Medical")));
$("period").onchange = $("group").onchange = drawHistory;
refresh().then(route);
setInterval(() => refresh(), 4000);
setInterval(() => { if (shown) drawStats(); }, 20000);
