// The page draws what the server sends; it computes no date and no label.

const find = (id) => document.getElementById(id);
const form = find("form");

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

function showError(text) {
  find("error").textContent = text;
  find("error").hidden = text === "";
}

function line(item) {
  const row = document.createElement("li");
  row.className = item.tone;
  const parts = [
    item.due_text,
    item.title,
    item.kind_text,
    item.label,
    item.note,
  ];
  for (const text of parts.filter(Boolean)) {
    const part = document.createElement("span");
    part.textContent = text;
    row.append(part);
  }
  const actions = document.createElement("span");
  actions.className = "actions";
  if (item.can.includes("tick")) {
    actions.append(button("Abhaken", () => tick(item.ref)));
  }
  if (item.can.includes("change")) {
    actions.append(button("Ändern", () => openChange(item.ref.entry)));
  }
  if (item.can.includes("delete")) {
    actions.append(button("Löschen", () => remove(item)));
  }
  row.append(actions);
  return row;
}

function button(text, action) {
  const control = document.createElement("button");
  control.type = "button";
  control.textContent = text;
  // The list redraws and re-sorts under the pointer, so the second click of a
  // double click would reach a button nobody aimed at.
  control.addEventListener("click", (event) => {
    if (event.detail <= 1) action();
  });
  return control;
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

async function write(key, method, url, body) {
  if (busy.has(key)) return;
  busy.add(key);
  try {
    const { response, answer } = await send(method, url, body);
    if (response.ok) render(answer);
    else showProblems([answer.error]);
  } catch {
    showProblems([NO_ANSWER]);
  } finally {
    busy.delete(key);
  }
}

function remove(item) {
  const key = `delete ${item.ref.entry}`;
  if (busy.has(key)) return;
  if (!confirm(`„${item.title}“ wirklich löschen?`)) return;
  write(key, "DELETE", `/api/entries/${item.ref.entry}`);
}

function tick(ref) {
  write(`tick ${ref.entry}`, "POST", "/api/tick", ref);
}

function render(wall) {
  showProblems(wall.problems.map((problem) => problem.text));
  const usable = wall.problems.length === 0;
  find("first").hidden = !(usable && wall.empty);
  find("new").hidden = !(usable && !wall.empty);
  const items = [
    ...wall.months.flatMap((month) => month.items),
    ...wall.beyond,
  ];
  find("entries").replaceChildren(...items.map(line));
}

let saving = false;

const FINISH_FIRST =
  "Bitte zuerst das offene Formular speichern oder schließen.";

// The entry the open form changes, as it was read; null: the form adds one.
let edited = null;
// Which opening of the form is on screen, so that a late answer leaves the
// next one alone.
let opening = 0;

function showForm(entry) {
  opening += 1;
  edited = entry;
  form.reset();
  showError("");
  find("form-title").textContent = entry ? "Eintrag ändern" : "Neuer Eintrag";
  find("due-label").textContent = entry ? "Termin" : "Erster Termin";
  if (entry) fillForm(entry);
  form.hidden = false;
  find("title").focus();
}

function fillForm(entry) {
  const fields = form.elements;
  fields.kind.value = entry.kind;
  fields.title.value = entry.title;
  fields.note.value = entry.note;
  fields.first_due.value = entry.due;
  [fields.every.value, fields.unit.value] = entry.every;
  fields.mode.value = entry.mode;
  fields.lead_days.value = entry.lead_days;
}

// What is typed into an open form is never thrown away: asking for another
// one only leads back to it.
function returnToForm(wanted) {
  if (wanted !== (edited?.id ?? null)) showError(FINISH_FIRST);
  find("title").focus();
}

function openForm() {
  if (form.hidden) showForm(null);
  else returnToForm(null);
}

async function openChange(id) {
  if (!form.hidden) {
    returnToForm(id);
    return;
  }
  try {
    const response = await fetch(`/api/entries/${id}`);
    const entry = response.ok ? await response.json() : null;
    // Another form may have been opened while this entry was fetched.
    if (!form.hidden) return;
    if (entry) showForm(entry);
    else if (response.status === 404) await sayGone();
    else showProblems(["Der Eintrag lässt sich nicht lesen."]);
  } catch {
    showProblems([NO_ANSWER]);
  }
}

// The entry asked for is not there: draw the wall as it is now and say so,
// unless the wall itself names a problem.
async function sayGone() {
  const wall = await load();
  if (wall?.problems.length === 0) showProblems([GONE]);
}

function leadDaysValue(typed) {
  if (typed === "") return null;
  return typed === "?" ? typed : Number(typed);
}

function draft() {
  const fields = new FormData(form);
  // A number field reports "" for text it cannot read, as for nothing typed.
  // Such text goes to the server as text, which refuses it.
  const leadDays = form.elements.lead_days.validity.badInput
    ? "?"
    : fields.get("lead_days");
  return {
    kind: fields.get("kind"),
    title: fields.get("title"),
    note: fields.get("note"),
    first_due: fields.get("first_due"),
    every: [Number(fields.get("every")), fields.get("unit")],
    mode: fields.get("mode"),
    lead_days: leadDaysValue(leadDays),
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

find("first").addEventListener("click", openForm);
find("new").addEventListener("click", openForm);
find("close").addEventListener("click", () => {
  form.hidden = true;
});
form.addEventListener("submit", save);
load();
