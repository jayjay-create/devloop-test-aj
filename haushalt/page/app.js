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
const WRITE_HEADERS = {
  "Content-Type": "application/json",
  "X-Haushalt": "1",
};

function showProblems(texts) {
  find("problems").textContent = texts.join(" ");
  find("problems").hidden = texts.length === 0;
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
  control.title = [item.title, item.due_text, item.kind_text, item.label]
    .filter(Boolean)
    .join(", ");
  // the space is where a narrow row breaks, instead of inside a word
  for (const part of parts) control.append(part, " ");
  once(control, () => openChange(item));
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
function settle(text, offered) {
  if (!typed()) {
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
  showProblems(wall.problems.map((problem) => problem.text));
  drawBoard(wall);
}

function drawBoard(wall) {
  const usable = !unreadable(wall);
  find("first").hidden = !(usable && wall.empty);
  find("new").hidden = !(usable && !wall.empty);
  find("board").hidden = !(usable && !wall.empty);
  find("tiles").replaceChildren(...wall.tiles.map(tile));
  find("months").replaceChildren(
    ...wall.months.map((data, index) =>
      month(data, index === 0 ? wall.today : null),
    ),
  );
  for (const name of ["beyond", "undated"]) {
    find(name).hidden = wall[name].length === 0;
    find(name)
      .querySelector("ul")
      .replaceChildren(...wall[name].map(listed));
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

function fillForm(entry) {
  const fields = form.elements;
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
    if (entry) showForm(entry, item);
    else if (response.status === 404) await sayGone();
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
    showProblems([...wall.problems.map((problem) => problem.text), GONE]);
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

// Draws what was ticked on the iPhone meanwhile. It draws only what is new,
// keeps the focus, and leaves the problems line alone unless the server's own
// problems changed: a message of the page stands there.
async function look() {
  const before = drawn;
  try {
    const response = await fetch("/api/wall");
    const wall = await response.json();
    const news = JSON.stringify(wall);
    if (before !== drawn || news === onScreen) return;
    const said = onScreen && JSON.stringify(JSON.parse(onScreen).problems);
    const focused = document.activeElement?.dataset.ref;
    const place = focused
      ? buttonsOf(focused).indexOf(document.activeElement)
      : -1;
    if (said === JSON.stringify(wall.problems)) {
      onScreen = news;
      drawn += 1;
      drawBoard(wall);
    } else {
      render(wall);
    }
    if (focused) buttonsOf(focused)[place]?.focus();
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
