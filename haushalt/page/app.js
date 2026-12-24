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
    // the space is where a narrow row breaks, instead of inside a word
    row.append(part, " ");
  }
  const actions = document.createElement("span");
  actions.className = "actions";
  if (item.can.includes("tick")) {
    actions.append(button("Abhaken", () => tick(item.ref)));
  }
  if (item.can.includes("change")) {
    actions.append(button("Ändern", () => openChange(item.ref.entry)));
  }
  if (item.can.includes("cancel")) {
    actions.append(button("Gekündigt", () => cancel(item)));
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
    else if (response.status === 404) await sayGone();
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

function cancel(item) {
  const key = `cancel ${item.ref.entry}`;
  if (busy.has(key)) return;
  const question = `„${item.title}“ ist gekündigt? Der Eintrag endet damit.`;
  if (!confirm(question)) return;
  write(key, "POST", `/api/entries/${item.ref.entry}/cancel`, {});
}

function tick(ref) {
  // Each occurrence has its own button: a contract can show several.
  write(`tick ${ref.entry} ${ref.key}`, "POST", "/api/tick", ref);
}

function render(wall) {
  showProblems(wall.problems.map((problem) => problem.text));
  const usable = wall.problems.length === 0;
  find("first").hidden = !(usable && wall.empty);
  find("new").hidden = !(usable && !wall.empty);
  const items = [
    ...wall.months.flatMap((month) => month.items),
    ...wall.beyond,
    ...wall.undated,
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

find("first").addEventListener("click", openForm);
find("new").addEventListener("click", openForm);
find("close").addEventListener("click", () => {
  form.hidden = true;
});
form.addEventListener("submit", save);
form.addEventListener("input", () => {
  showFields();
  showPreview();
});
load();
