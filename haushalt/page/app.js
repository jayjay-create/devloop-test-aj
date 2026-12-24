// The page draws what the server sends; it computes no date and no label.

const find = (id) => document.getElementById(id);
const form = find("form");

const NO_ANSWER = "Der Server antwortet nicht.";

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
  return row;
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

function openForm() {
  // What is typed into an open form is never thrown away.
  if (form.hidden) {
    form.reset();
    showError("");
    form.hidden = false;
  }
  find("title").focus();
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
  try {
    const response = await fetch("/api/entries", {
      method: "POST",
      headers: { "Content-Type": "application/json", "X-Haushalt": "1" },
      body: JSON.stringify(draft()),
    });
    const answer = await response.json();
    if (!response.ok) {
      showError(answer.error);
      return;
    }
    form.hidden = true;
    render(answer);
  } catch {
    showError(NO_ANSWER);
  } finally {
    saving = false;
  }
}

async function load() {
  try {
    const response = await fetch("/api/wall");
    render(await response.json());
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
