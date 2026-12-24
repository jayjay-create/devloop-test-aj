// The page draws what the server sends; it computes no date and no label.

const find = (id) => document.getElementById(id);
const form = find("form");

for (let day = 1; day <= 31; day += 1) {
  const column = document.createElement("span");
  column.textContent = day;
  find("days").append(column);
}

const NO_ANSWER = "Der Server antwortet nicht.";
const GONE = "Den Eintrag gibt es nicht mehr.";
const DATE_GONE = "Dieser Termin ist nicht mehr offen.";
const WRITE_HEADERS = {
  "Content-Type": "application/json",
  "X-Haushalt": "1",
};

// Each problem stands alone: a sentence of the page, or what the server names,
// with the command to type where there is one.
function problemBox(problem) {
  const { text, command } =
    typeof problem === "string" ? { text: problem } : problem;
  const box = element("div", "problem");
  box.append(element("p", "", text));
  if (command) box.append(element("code", "command", command));
  return box;
}

let problemsSaid = "[]";

function showProblems(problems) {
  // drawn only when it changes: what is marked in it stays marked
  const news = JSON.stringify(problems);
  if (news === problemsSaid) return;
  problemsSaid = news;
  find("problems").replaceChildren(...problems.map(problemBox));
  find("problems").hidden = problems.length === 0;
}

// Only a data file that cannot be read leaves nothing to show; what keeps
// Reminders from being reached does not.
function unreadable(wall) {
  return wall.problems.some((problem) => problem.code === "data_unreadable");
}

function showError(text) {
  find("error").textContent = text;
  find("error").hidden = text === "";
}

function element(tag, className, text) {
  const node = document.createElement(tag);
  node.className = className;
  if (text !== undefined) node.textContent = text;
  return node;
}

// A control the first click of a double click may have moved, or put under the
// pointer, does nothing on the second.
function once(control, action) {
  control.addEventListener("click", (event) => {
    if (event.detail <= 1) action();
    else event.preventDefault();
  });
}

// The button of an entry, wherever it stands: a click opens its panel.
function opener(item, className, parts) {
  const control = element(
    "button",
    `${className} kind-${item.kind} ${item.tone}`,
  );
  control.type = "button";
  control.dataset.ref = `${item.ref.entry} ${item.ref.key}`;
  // a name too long for the button is cut, so the whole of it is here
  control.item = item;
  control.title = [item.title, item.due_text, item.kind_text, item.label]
    .filter(Boolean)
    .join(", ");
  // the space is where a narrow row breaks, instead of inside a word
  for (const part of parts) control.append(part, " ");
  once(control, () => openChange(control.item));
  return control;
}

function texts(...pairs) {
  return pairs
    .filter(([, text]) => text)
    .map(([className, text]) => element("span", className, text));
}

function tile(item) {
  const box = element("div", "tile");
  const parts = texts(
    ["countdown", item.countdown],
    ["name", item.title],
    ["label", item.label],
  );
  box.append(opener(item, "card", parts));
  return box;
}

function mark(item) {
  const row = document.createElement("li");
  row.dataset.column = item.column;
  const parts = texts(
    ["mark", String(item.day)],
    ["name", item.title],
    ["earlier", item.earlier],
    ["label", item.label],
  );
  row.append(opener(item, "marked", parts));
  return row;
}

function listed(item) {
  const row = document.createElement("li");
  const parts = texts(
    // without a date, the heading of the list says so
    ["due", item.due && item.due_text],
    ["name", item.title],
    ["kind", item.kind_text],
    ["label", item.label],
  );
  row.append(opener(item, "listed", parts));
  return row;
}

// Makes `node` show what `fresh` shows without replacing it: it keeps the
// focus, and a click begun on it still reaches it.
function sync(node, fresh) {
  if (node.nodeType === Node.TEXT_NODE) {
    if (node.data !== fresh.data) node.data = fresh.data;
    return;
  }
  if (fresh.item) node.item = fresh.item;
  for (const name of node.getAttributeNames()) {
    if (!fresh.hasAttribute(name)) node.removeAttribute(name);
  }
  for (const name of fresh.getAttributeNames()) {
    const value = fresh.getAttribute(name);
    if (node.getAttribute(name) !== value) node.setAttribute(name, value);
  }
  const wanted = [...fresh.childNodes];
  wanted.forEach((child, index) => {
    const has = node.childNodes[index];
    if (!has) node.append(child);
    else if (has.nodeName === child.nodeName) sync(has, child);
    else has.replaceWith(child);
  });
  while (node.childNodes.length > wanted.length) node.lastChild.remove();
}

// Makes `parent` hold what `nodes` show. A node that has the same key as one
// of them stays: the page never gets shorter in between, so it does not
// scroll.
function redraw(parent, nodes, keyOf, update = sync) {
  const old = new Map([...parent.children].map((node) => [keyOf(node), node]));
  const next = nodes.map((node) => {
    const kept = old.get(keyOf(node));
    if (!kept) return node;
    update(kept, node);
    return kept;
  });
  for (const node of [...parent.children]) {
    if (!next.includes(node)) node.remove();
  }
  next.forEach((node, index) => {
    const there = parent.children[index];
    if (there !== node) parent.insertBefore(node, there ?? null);
  });
}

const refOf = (node) => node.querySelector("button").dataset.ref;
const monthOf = (row) => row.querySelector(".month-name").textContent;

// A row of the planner stays for its month; its entries are redrawn one by one.
function syncMonth(row, fresh) {
  sync(row.querySelector(".count"), fresh.querySelector(".count"));
  const lanes = row.querySelector(".lanes");
  const line = lanes.querySelector(".today");
  const wanted = fresh.querySelector(".today");
  if (line && wanted) sync(line, wanted);
  else if (wanted) lanes.prepend(wanted);
  else line?.remove();
  const track = fresh.querySelector(".track");
  redraw(row.querySelector(".track"), [...track.children], refOf);
}

function month(data, today) {
  const row = element("div", "row");
  const lanes = element("div", "lanes");
  const track = element("ul", "track");
  track.append(...data.items.map(mark));
  if (today) {
    // before the entries, so that they are painted over it
    const line = element("span", "today");
    line.style.left = `${((today - 1) / 31) * 100}%`;
    lanes.append(line);
  }
  lanes.append(track);
  const count = element(
    "span",
    data.busy ? "count busy" : "count",
    String(data.count),
  );
  row.append(element("span", "month-name", data.label), lanes, count);
  return row;
}

const GAP = 4;

// Puts each entry of a month at its day, and one that would overlap another
// into a further line. Only the page knows how wide a name is.
function arrange(track) {
  const width = track.getBoundingClientRect().width;
  if (width === 0) return;
  const day = width / 31;
  // the style sheet says how high a lane is
  const lane = parseFloat(getComputedStyle(track).getPropertyValue("--lane"));
  const lines = [];
  for (const row of track.children) {
    const column = Number(row.dataset.column);
    row.classList.remove("flipped");
    row.style.cssText = "left: 0";
    const wanted = row.getBoundingClientRect().width;
    const after = width - (column - 1) * day;
    const before = column * day;
    // near the month's end the name stands left of the day
    const flipped = wanted > after && before > after;
    const taken = Math.min(wanted, flipped ? before : after);
    const start = flipped ? before - taken : (column - 1) * day;
    row.classList.toggle("flipped", flipped);
    row.style.left = `${start}px`;
    row.style.width = `${taken}px`;
    const free = (line) =>
      line.every(
        ([from, to]) => start >= to + GAP || start + taken + GAP <= from,
      );
    let index = lines.findIndex(free);
    if (index < 0) index = lines.push([]) - 1;
    lines[index].push([start, start + taken]);
    row.style.top = `${index * lane}px`;
  }
  track.style.height = `${Math.max(lines.length, 1) * lane}px`;
}

function arrangeAll() {
  for (const track of document.querySelectorAll(".track")) arrange(track);
}

async function send(method, url, body) {
  const response = await fetch(url, {
    method,
    headers: WRITE_HEADERS,
    body: JSON.stringify(body),
  });
  return { response, answer: await response.json() };
}

// The controls whose write is running, by key; each starts no second one.
const busy = new Set();

async function write(key, method, url, body, done) {
  if (busy.has(key)) return;
  busy.add(key);
  const sent = opening;
  const date = shown?.ref.key;
  // whether the panel, and the date on it, that the write was started from are
  // still the ones on screen
  const current = () =>
    sent === opening && shown?.ref.key === date && !form.hidden;
  try {
    const { response, answer } = await send(method, url, body);
    if (response.ok) {
      render(answer);
      if (current()) done();
    } else if (response.status === 404) {
      await sayGone();
      if (current()) settle(GONE, []);
    } else if (current()) {
      showError(answer.error);
    } else {
      showProblems([answer.error]);
    }
  } catch {
    if (current()) showError(NO_ANSWER);
    else showProblems([NO_ANSWER]);
  } finally {
    busy.delete(key);
  }
}

// After an action of the panel it closes, unless that would discard what is
// typed; then it stays and says what happened.
// A panel the person did not act on stays open (`stay`).
function settle(text, offered, stay = false) {
  if (!stay && !typed()) {
    form.hidden = true;
    return;
  }
  showError("");
  find("status").textContent = text;
  find("status").hidden = false;
  find("facts").hidden = true;
  for (const id of ["tick", "cancel", "delete", "save"]) {
    if (!offered.includes(id)) find(id).hidden = true;
  }
}

function remove() {
  const { ref, title } = shown;
  const key = `delete ${ref.entry}`;
  if (busy.has(key)) return;
  if (!confirm(`„${title}“ wirklich löschen?`)) return;
  write(key, "DELETE", `/api/entries/${ref.entry}`, undefined, () =>
    settle(GONE, []),
  );
}

function cancel() {
  const { ref, title } = shown;
  const key = `cancel ${ref.entry}`;
  if (busy.has(key)) return;
  const question = `„${title}“ ist gekündigt? Der Eintrag endet damit.`;
  if (!confirm(question)) return;
  write(key, "POST", `/api/entries/${ref.entry}/cancel`, {}, () =>
    settle(GONE, []),
  );
}

function tick() {
  const { ref } = shown;
  // Each occurrence is ticked on its own: a contract can show several.
  write(`tick ${ref.entry} ${ref.key}`, "POST", "/api/tick", ref, () =>
    settle("Abgehakt.", ["cancel", "delete", "save"]),
  );
}

// What is on screen, and how often it was drawn: a look for news that was
// sent before the latest drawing is old.
let onScreen = "";
let drawn = 0;

function render(wall) {
  onScreen = JSON.stringify(wall);
  drawn += 1;
  showProblems(wall.problems);
  drawBoard(wall);
}

function drawBoard(wall) {
  const usable = !unreadable(wall);
  find("first").hidden = !(usable && wall.empty);
  find("new").hidden = !(usable && !wall.empty);
  find("board").hidden = !(usable && !wall.empty);
  redraw(find("tiles"), wall.tiles.map(tile), refOf);
  const months = wall.months.map((data, index) =>
    month(data, index === 0 ? wall.today : null),
  );
  redraw(find("months"), months, monthOf, syncMonth);
  for (const name of ["beyond", "undated"]) {
    find(name).hidden = wall[name].length === 0;
    redraw(find(name).querySelector("ul"), wall[name].map(listed), refOf);
  }
  arrangeAll();
}

let saving = false;

const FINISH_FIRST =
  "Bitte zuerst das offene Formular speichern oder schließen.";

// The entry the open form changes, as it was read; null: the form adds one.
let edited = null;
// Which opening of the form is on screen, so that a late answer leaves the
// next one alone.
let opening = 0;
// The occurrence the panel was opened on, as the wall shows it.
let shown = null;
// The fields as the panel was filled.
let filled = "";

// Everything the form holds, also what the chosen kind does not show.
function values() {
  return JSON.stringify(
    [...form.elements]
      .filter((field) => field.name)
      .map((field) => [field.value, field.validity.badInput]),
  );
}

// Whether something was typed since the panel was filled.
function typed() {
  return values() !== filled;
}

// Name, kind, countdown and date of the occurrence, and what can be done.
function showItem(item) {
  shown = item;
  form.className = item ? `kind-${item.kind} ${item.tone}` : "";
  find("form-title").textContent = item ? item.title : "Neuer Eintrag";
  const facts = item
    ? [item.kind_text, item.countdown, item.due_text, item.label]
    : [];
  find("facts").textContent = facts.filter(Boolean).join(" · ");
  find("facts").hidden = !item;
  find("status").hidden = true;
  for (const id of ["tick", "cancel", "delete"]) {
    find(id).hidden = !item?.can.includes(id);
  }
}

function showForm(entry, item) {
  opening += 1;
  edited = entry;
  form.reset();
  showError("");
  showItem(item);
  find("save").hidden = false;
  find("due-label").textContent = entry ? "Termin" : "Erster Termin";
  if (entry) fillForm(entry);
  filled = values();
  showFields();
  showPreview();
  form.hidden = false;
  find("title").focus();
}

function fillForm(entry, fields = form.elements) {
  fields.kind.value = entry.kind;
  fields.title.value = entry.title;
  fields.note.value = entry.note;
  fields.lead_days.value = entry.lead_days;
  if (entry.kind === "cancellation") {
    fields.contract_end.value = entry.contract_end;
    [fields.notice.value, fields.notice_unit.value] = entry.notice;
    fields.renews.value = entry.renewal ? "yes" : "no";
    if (entry.renewal) {
      [fields.renewal.value, fields.renewal_unit.value] = entry.renewal;
    }
    return;
  }
  fields.first_due.value = entry.due;
  [fields.every.value, fields.unit.value] = entry.every;
  fields.mode.value = entry.mode;
}

function showFields() {
  const contract = form.elements.kind.value === "cancellation";
  find("repeat-fields").hidden = contract;
  find("contract-fields").hidden = !contract;
  find("renewal-fields").hidden = form.elements.renews.value === "no";
}

// Which request for a preview is the latest, so that a late answer to an
// earlier one is dropped.
let previewed = 0;

// The deadline of a contract as typed, before it is saved. What cannot be
// computed shows nothing; saving says why.
async function showPreview() {
  previewed += 1;
  const sent = previewed;
  const preview = find("preview");
  // What stands there is about other values than the ones asked for now.
  preview.hidden = true;
  let text = "";
  if (form.elements.kind.value === "cancellation") {
    try {
      const body = { ...draft(), id: edited?.id };
      const { response, answer } = await send("POST", "/api/preview", body);
      if (response.ok) text = answer.text;
    } catch {
      // nothing to show
    }
  }
  if (sent !== previewed) return;
  preview.textContent = text;
  preview.hidden = text === "";
}

// What is typed into an open form is never thrown away: asking for another
// one only leads back to it.
function returnToForm(wanted) {
  if (wanted !== (edited?.id ?? null)) showError(FINISH_FIRST);
  find("title").focus();
}

function openForm() {
  if (form.hidden || !typed()) showForm(null, null);
  else returnToForm(null);
}

// Which click on an entry is the latest, so that a late answer to an earlier
// one is dropped.
let asked = 0;

async function openChange(item) {
  const id = item.ref.entry;
  asked += 1;
  const sent = asked;
  const at = drawn;
  const seen = opening;
  if (!form.hidden && id === edited?.id) {
    // another occurrence of the same entry: the fields stay as they are
    showItem(item);
    returnToForm(id);
    return;
  }
  if (!form.hidden && typed()) {
    returnToForm(id);
    return;
  }
  try {
    const response = await fetch(`/api/entries/${id}`);
    const entry = response.ok ? await response.json() : null;
    // Another entry may have been clicked or another form opened, or
    // something typed, while this one was fetched.
    if (sent !== asked || seen !== opening) return;
    if (!form.hidden && typed()) {
      returnToForm(id);
      return;
    }
    if (entry) {
      showForm(entry, item);
      // a look drew while the entry was fetched: `item` may be of before it
      if (at !== drawn) await catchUp(JSON.parse(onScreen));
    } else if (response.status === 404) await sayGone();
    else showProblems(["Der Eintrag lässt sich nicht lesen."]);
  } catch {
    showProblems([NO_ANSWER]);
  }
}

// The entry asked for is not there: draw the wall as it is now and say so,
// unless the wall cannot be read at all.
async function sayGone() {
  const wall = await load();
  if (wall && !unreadable(wall)) {
    showProblems([...wall.problems, GONE]);
  }
}

// What a number field holds: null for nothing typed. A number field reports ""
// also for text it cannot read; such text goes to the server as text, which
// refuses it.
function typedNumber(name) {
  const field = form.elements[name];
  if (field.validity.badInput) return "?";
  return field.value === "" ? null : Number(field.value);
}

function draft() {
  const fields = new FormData(form);
  const common = {
    kind: fields.get("kind"),
    title: fields.get("title"),
    note: fields.get("note"),
    lead_days: typedNumber("lead_days"),
  };
  if (common.kind === "cancellation") {
    return {
      ...common,
      contract_end: fields.get("contract_end"),
      notice: [typedNumber("notice"), fields.get("notice_unit")],
      renewal:
        fields.get("renews") === "no"
          ? null
          : [typedNumber("renewal"), fields.get("renewal_unit")],
    };
  }
  return {
    ...common,
    first_due: fields.get("first_due"),
    every: [Number(fields.get("every")), fields.get("unit")],
    mode: fields.get("mode"),
  };
}

async function save(event) {
  event.preventDefault();
  if (saving) return;
  saving = true;
  showError("");
  const sent = opening;
  const [method, url, body] = edited
    ? ["PUT", `/api/entries/${edited.id}`, { ...draft(), seen_due: edited.due }]
    : ["POST", "/api/entries", draft()];
  // A closed or replaced form shows nothing: the problems line takes over.
  const say = (text) => {
    if (sent === opening && !form.hidden) showError(text);
    else showProblems([text]);
  };
  try {
    const { response, answer } = await send(method, url, body);
    if (!response.ok) {
      // First the redraw: it would wipe what is said on the problems line.
      if (response.status === 404) await load();
      say(answer.error);
      return;
    }
    if (sent === opening) form.hidden = true;
    render(answer);
  } catch {
    say(NO_ANSWER);
  } finally {
    saving = false;
  }
}

async function load() {
  try {
    const response = await fetch("/api/wall");
    const wall = await response.json();
    render(wall);
    return wall;
  } catch {
    showProblems([NO_ANSWER]);
  }
}

// How often the open page looks for what changed without it, in milliseconds.
const LOOK_EVERY = 60_000;

// The buttons of one occurrence: its tile and its place on the planner.
function buttonsOf(ref) {
  return [...document.querySelectorAll(`[data-ref="${CSS.escape(ref)}"]`)];
}

// Puts the values the entry has by now into the fields nothing was typed into.
function refill(entry) {
  const copy = form.cloneNode(true);
  copy.reset();
  fillForm(entry, copy.elements);
  const fields = [...form.elements].filter((field) => field.name);
  const before = JSON.parse(filled);
  const after = fields.map((field, index) => {
    const { value } = copy.elements[field.name];
    const [was, unreadableText] = before[index];
    const untouched =
      field.value === was && field.validity.badInput === unreadableText;
    if (untouched && field.value !== value) field.value = value;
    return [value, false];
  });
  filled = JSON.stringify(after);
  edited = entry;
  showFields();
  showPreview();
}

// The open panel after its entry changed without it: it shows the date as the
// wall has it now, or says that this date, or the entry, is not there.
function refreshPanel(wall, entry) {
  if (!entry) {
    settle(GONE, [], true);
    return;
  }
  refill(entry);
  const { ref } = shown;
  const item = [
    ...wall.tiles,
    ...wall.months.flatMap((data) => data.items),
    ...wall.beyond,
    ...wall.undated,
  ].find((i) => i.ref.entry === ref.entry && i.ref.key === ref.key);
  if (item) {
    if (JSON.stringify(item) !== JSON.stringify(shown)) showItem(item);
    return;
  }
  form.className = `kind-${entry.kind}`;
  find("form-title").textContent = entry.title;
  // where the panel already says what happened to the date, that stands
  if (find("status").hidden) {
    settle(DATE_GONE, ["cancel", "delete", "save"], true);
  }
}

// The entry the open panel changes, as it is now; null: it is not there,
// undefined: it cannot be read now.
async function fetchEdited() {
  const response = await fetch(`/api/entries/${edited.id}`);
  if (response.status === 404) return null;
  if (!response.ok) return undefined;
  const entry = await response.json();
  return entry.ended ? null : entry;
}

// A press moves nothing from under the pointer: what a look found waits for
// its end.
let held = false;
const waiting = [];

function release() {
  if (!held) return;
  held = false;
  // not before the click of this release has reached its target
  setTimeout(() => {
    for (const go of waiting.splice(0)) go();
  });
}

document.addEventListener("pointerdown", () => (held = true), true);
document.addEventListener("pointerup", release, true);
document.addEventListener("pointercancel", release, true);
// where the release never reaches the page
window.addEventListener("blur", release);
document.addEventListener("pointermove", (event) => {
  if (event.buttons === 0) release();
});

// Whether the open panel still has to catch up with what was drawn.
let behind = false;

async function pressEnds() {
  while (held) await new Promise((go) => waiting.push(go));
}

// Brings the open panel up to what `wall`, just drawn, shows.
async function catchUp(wall) {
  behind = false;
  if (form.hidden || !edited) return;
  // until the entry and the wall are both read, a later look tries again
  behind = true;
  if (unreadable(wall)) return;
  const [seen, mine] = [opening, drawn];
  const entry = await fetchEdited();
  await pressEnds();
  if (entry === undefined || seen !== opening || mine !== drawn) return;
  behind = false;
  if (!form.hidden) refreshPanel(wall, entry);
}

// Draws what was ticked on the iPhone meanwhile. It draws only what is new,
// and leaves the problems line alone unless the server's own problems changed:
// a message of the page stands there.
async function look() {
  const before = drawn;
  try {
    const response = await fetch("/api/wall");
    const wall = await response.json();
    const news = JSON.stringify(wall);
    await pressEnds();
    if (before !== drawn) return;
    // the server answers again
    const silent = find("problems").textContent === NO_ANSWER;
    if (find("error").textContent === NO_ANSWER) showError("");
    const said = onScreen && JSON.stringify(JSON.parse(onScreen).problems);
    if (silent || said !== JSON.stringify(wall.problems)) {
      showProblems(wall.problems);
    }
    if (news === onScreen && !behind) return;
    const focused = document.activeElement?.dataset.ref;
    const place = focused
      ? buttonsOf(focused).indexOf(document.activeElement)
      : -1;
    onScreen = news;
    drawn += 1;
    drawBoard(wall);
    // a button that had to be drawn anew takes the focus, without scrolling
    if (focused && !document.activeElement?.dataset.ref) {
      buttonsOf(focused)[place]?.focus({ preventScroll: true });
    }
    await catchUp(wall);
  } catch {
    // no news; a write says it where the server does not answer
  }
}

find("first").addEventListener("click", openForm);
find("new").addEventListener("click", openForm);
function close() {
  form.hidden = true;
}

once(find("tick"), tick);
once(find("cancel"), cancel);
once(find("delete"), remove);
once(find("close"), close);
// the form's own submit saves; this only holds back a second click
once(find("save"), () => {});
document.addEventListener("keydown", (event) => {
  if (event.key === "Escape" && !event.isComposing) close();
});
// the width of the days, whose height the arranging does not change
new ResizeObserver(arrangeAll).observe(find("days"));
form.addEventListener("submit", save);
form.addEventListener("input", () => {
  showFields();
  showPreview();
});
setInterval(look, LOOK_EVERY);
window.addEventListener("focus", look);
load();
