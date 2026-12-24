"""The page in a real browser against the real server, started as a program."""

import itertools
import json
import re
import selectors
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path

import pytest
from playwright.sync_api import Locator, Page, Route, expect

ROOT = Path(__file__).parent.parent


class Program:
    def __init__(self, data_file: Path) -> None:
        self.data_file = data_file
        self.process: subprocess.Popen | None = None

    def start(self) -> str:
        self.process = subprocess.Popen(
            [sys.executable, "-m", "haushalt", "--data", self.data_file, "--port", "0"],
            cwd=ROOT,
            stdout=subprocess.PIPE,
            text=True,
        )
        assert self.process.stdout is not None
        with selectors.DefaultSelector() as selector:
            selector.register(self.process.stdout, selectors.EVENT_READ)
            assert selector.select(timeout=10), "the server did not say its address"
        line = self.process.stdout.readline()
        address = re.search(r"http://127\.0\.0\.1:\d+/", line)
        assert address, f"no address in: {line!r}"
        return address.group()

    def stop(self) -> None:
        if self.process is not None:
            self.process.terminate()
            self.process.wait(timeout=10)
            if self.process.stdout is not None:
                self.process.stdout.close()
            self.process = None


@pytest.fixture
def program(data_file):
    program = Program(data_file)
    yield program
    program.stop()


@pytest.fixture(autouse=True)
def short_wait(page: Page):
    page.set_default_timeout(5000)
    expect.set_options(timeout=5000)


def add(page: Page, kind: str, title: str, first_due: str) -> None:
    page.get_by_label("Art").select_option(label=kind)
    page.get_by_label("Name").fill(title)
    page.get_by_label("Erster Termin").fill(first_due)
    page.get_by_role("button", name="Speichern").click()


def test_the_empty_page_leads_to_the_first_entry_and_then_hides_the_button(
    page: Page, program
):
    page.goto(program.start())
    first = page.get_by_role("button", name="Ersten Eintrag anlegen")

    expect(first).to_be_visible()
    first.click()
    add(page, "Wartung", "Rauchmelder prüfen", "2027-01-12")

    expect(page.get_by_role("listitem")).to_have_count(1)
    expect(first).to_be_hidden()


def test_two_entries_are_listed_also_after_a_restart(page: Page, program):
    page.goto(program.start())
    errors = []
    page.on("pageerror", lambda error: errors.append(error))
    page.get_by_role("button", name="Ersten Eintrag anlegen").click()
    add(page, "Wartung", "Rauchmelder prüfen", "2027-01-12")
    page.get_by_role("button", name="Neuer Eintrag").click()
    add(page, "Prüftermin", "TÜV", "2027-03-31")
    expect(page.get_by_role("listitem")).to_have_count(2)

    program.stop()
    page.goto(program.start())

    expect(page.get_by_role("listitem")).to_contain_text(["Rauchmelder prüfen", "TÜV"])
    expect(page.get_by_role("listitem").first).to_contain_text("Wartung")
    expect(page.get_by_role("listitem").first).to_contain_text("12.01.2027")
    assert errors == []


def test_a_refused_entry_stays_in_the_form_with_the_reason(page: Page, program):
    page.goto(program.start())
    page.get_by_role("button", name="Ersten Eintrag anlegen").click()

    add(page, "Wartung", "   ", "2027-01-12")

    expect(page.get_by_role("alert")).to_have_text("Bitte einen Namen eingeben.")
    expect(page.get_by_label("Erster Termin")).to_have_value("2027-01-12")
    expect(page.get_by_role("listitem")).to_have_count(0)


def test_an_unreadable_data_file_is_shown(page: Page, program, data_file):
    data_file.parent.mkdir()
    data_file.write_text("{ half")

    page.goto(program.start())

    expect(page.get_by_role("alert")).to_contain_text("nicht lesbar")
    expect(page.get_by_role("button", name="Ersten Eintrag anlegen")).to_be_hidden()


def open_form(page: Page, program) -> None:
    page.goto(program.start())
    page.get_by_role("button", name="Ersten Eintrag anlegen").click()


def test_a_lead_that_is_no_number_is_refused_and_not_replaced(page: Page, program):
    open_form(page, program)
    page.get_by_label("Erinnerung").press_sequentially("1e")

    add(page, "Wartung", "Rauchmelder", "2027-01-12")

    expect(page.get_by_role("alert")).to_contain_text("0 bis 3650")
    expect(page.get_by_role("listitem")).to_have_count(0)


def test_saving_twice_at_once_creates_one_entry(page: Page, program):
    open_form(page, program)
    page.get_by_label("Name").fill("Rauchmelder")
    page.get_by_label("Erster Termin").fill("2027-01-12")

    with page.expect_response("**/api/entries"):
        page.evaluate(
            "const f = document.getElementById('form');"
            "f.requestSubmit(); f.requestSubmit();"
        )

    page.reload()
    expect(page.get_by_role("listitem")).to_have_count(1)


def test_pressing_the_open_button_again_keeps_what_was_typed(page: Page, program):
    open_form(page, program)
    page.get_by_label("Name").fill("Rauchmelder")

    page.get_by_role("button", name="Ersten Eintrag anlegen").click()

    expect(page.get_by_label("Name")).to_have_value("Rauchmelder")


def test_everything_typed_is_saved_and_the_note_is_listed(
    page: Page, program, data_file
):
    open_form(page, program)
    page.get_by_label("Notiz").fill("im Flur")
    page.get_by_label("Wiederholung alle").fill("3")
    page.get_by_label("Einheit").select_option(label="Wochen")
    page.get_by_label("Zählweise").select_option(label="in festem Rhythmus")
    page.get_by_label("Erinnerung").fill("5")

    add(page, "Wartung", "Rauchmelder", "2027-01-12")

    expect(page.get_by_role("listitem")).to_contain_text("im Flur")
    [entry] = json.loads(data_file.read_text())["entries"].values()
    assert entry["note"] == "im Flur"
    assert entry["every"] == [3, "weeks"]
    assert entry["mode"] == "fixed"
    assert entry["lead_days"] == 5


def add_fixed(page: Page, program, title: str = "Rauchmelder") -> None:
    """A monthly job on the 31st, far enough ahead that today does not matter."""
    open_form(page, program)
    page.get_by_label("Wiederholung alle").fill("1")
    page.get_by_label("Einheit").select_option(label="Monate")
    page.get_by_label("Zählweise").select_option(label="in festem Rhythmus")
    add(page, "Wartung", title, "2099-01-31")
    expect(page.get_by_role("listitem")).to_have_count(1)


def test_an_entry_is_ticked_off_and_shows_the_next_date(page: Page, program):
    add_fixed(page, program)

    page.get_by_role("button", name="Abhaken").click()

    expect(page.get_by_role("listitem")).to_contain_text("28.02.2099")


def test_ticking_twice_at_once_ticks_once(page: Page, program):
    add_fixed(page, program)
    asked = []
    page.on("request", lambda request: asked.append(request.url))

    with page.expect_response("**/api/tick"):
        page.evaluate(
            "const b = [...document.querySelectorAll('li button')]"
            ".find((b) => b.textContent === 'Abhaken');"
            "b.click(); b.click();"
        )

    expect(page.get_by_role("listitem")).to_contain_text("28.02.2099")
    assert len([url for url in asked if url.endswith("/api/tick")]) == 1


def test_a_tick_that_fails_is_said(page: Page, program, data_file):
    add_fixed(page, program)
    data_file.write_text("{ half")

    page.get_by_role("button", name="Abhaken").click()

    expect(page.get_by_role("alert")).to_contain_text("Nichts wurde geändert")


def test_a_change_shows_the_current_values_and_stores_the_new_ones(
    page: Page, program, data_file
):
    open_form(page, program)
    page.get_by_label("Notiz").fill("im Flur")
    page.get_by_label("Wiederholung alle").fill("3")
    page.get_by_label("Einheit").select_option(label="Wochen")
    page.get_by_label("Zählweise").select_option(label="in festem Rhythmus")
    page.get_by_label("Erinnerung").fill("5")
    add(page, "Prüftermin", "TÜV", "2099-01-12")
    # A fresh page: the hidden form holds nothing from adding.
    page.reload()

    page.get_by_role("button", name="Ändern").click()

    expect(page.get_by_label("Name")).to_be_visible()
    expect(page.get_by_label("Art")).to_have_value("inspection")
    expect(page.get_by_label("Name")).to_have_value("TÜV")
    expect(page.get_by_label("Notiz")).to_have_value("im Flur")
    label = page.get_by_label("Termin", exact=True)
    expect(label).to_have_value("2099-01-12")
    expect(page.get_by_label("Wiederholung alle")).to_have_value("3")
    expect(page.get_by_label("Einheit")).to_have_value("weeks")
    expect(page.get_by_label("Zählweise")).to_have_value("fixed")
    expect(page.get_by_label("Erinnerung")).to_have_value("5")

    page.get_by_label("Name").fill("Hauptuntersuchung")
    page.get_by_role("button", name="Speichern").click()

    expect(page.get_by_role("listitem")).to_contain_text("Hauptuntersuchung")
    expect(page.get_by_label("Name")).to_be_hidden()
    [entry] = json.loads(data_file.read_text())["entries"].values()
    assert (entry["title"], entry["note"]) == ("Hauptuntersuchung", "im Flur")


def test_an_open_form_is_not_thrown_away_by_another_action(page: Page, program):
    add_fixed(page, program)
    page.get_by_role("button", name="Neuer Eintrag").click()
    page.get_by_label("Name").fill("halb getippt")

    page.get_by_role("button", name="Ändern").click()

    expect(page.get_by_role("alert")).to_contain_text("speichern oder schließen")
    expect(page.get_by_label("Name")).to_have_value("halb getippt")

    page.get_by_role("button", name="Schließen").click()
    page.get_by_role("button", name="Ändern").click()
    page.get_by_label("Name").fill("halb geändert")
    page.get_by_role("button", name="Neuer Eintrag").click()

    expect(page.get_by_role("alert")).to_contain_text("speichern oder schließen")
    page.get_by_role("button", name="Ändern").click()
    expect(page.get_by_label("Name")).to_have_value("halb geändert")

    page.get_by_role("button", name="Abhaken").click()

    expect(page.get_by_role("listitem")).to_contain_text("28.02.2099")
    expect(page.get_by_label("Name")).to_have_value("halb geändert")

    page.get_by_role("button", name="Speichern").click()

    # the form still held the date from before the tick
    expect(page.get_by_role("listitem")).to_contain_text("halb geändert")
    expect(page.get_by_role("listitem")).to_contain_text("28.02.2099")


def test_a_late_answer_to_a_save_leaves_a_newly_opened_form_alone(page: Page, program):
    add_fixed(page, program)
    held: list[Route] = []
    page.route("**/api/entries", lambda route: held.append(route))
    page.get_by_role("button", name="Neuer Eintrag").click()
    add(page, "Wartung", "zweiter", "2099-02-01")
    page.get_by_role("button", name="Schließen").click()
    page.get_by_role("button", name="Neuer Eintrag").click()
    page.get_by_label("Name").fill("dritter")

    held[0].continue_()

    expect(page.get_by_role("listitem")).to_have_count(2)
    expect(page.get_by_label("Name")).to_be_visible()
    expect(page.get_by_label("Name")).to_have_value("dritter")


def test_a_form_opened_while_an_entry_is_fetched_is_left_alone(page: Page, program):
    add_fixed(page, program)
    held: list[Route] = []
    page.route("**/api/entries/*", lambda route: held.append(route))
    # Tells when the page has done what it does with the answer: a timer runs
    # only after everything that waited for the body.
    page.evaluate(
        "() => {"
        "const read = Response.prototype.json;"
        "Response.prototype.json = async function () {"
        "  const body = await read.call(this);"
        "  setTimeout(() => { document.body.dataset.handled = 'yes'; });"
        "  return body;"
        "};"
        "}"
    )
    page.get_by_role("button", name="Ändern").click()
    page.get_by_role("button", name="Neuer Eintrag").click()
    page.get_by_label("Name").fill("neu getippt")

    held[0].continue_()
    expect(page.locator("body")).to_have_attribute("data-handled", "yes")

    expect(page.get_by_label("Name")).to_have_value("neu getippt")


def test_an_entry_is_deleted_after_asking(page: Page, program):
    add_fixed(page, program)
    delete = page.get_by_role("button", name="Löschen")
    asked = []

    def answer(dialog):
        asked.append(dialog.message)
        if len(asked) == 1:
            dialog.dismiss()
        else:
            dialog.accept()

    page.on("dialog", answer)
    delete.click()
    page.reload()
    expect(page.get_by_role("listitem")).to_have_count(1)

    delete.click()

    expect(page.get_by_role("listitem")).to_have_count(0)
    expect(page.get_by_role("button", name="Ersten Eintrag anlegen")).to_be_visible()
    assert "Rauchmelder" in asked[0]


def test_deleting_twice_at_once_deletes_once(page: Page, program):
    add_fixed(page, program)
    asked = []
    page.on("request", lambda request: asked.append(request.method))
    dialogs = []

    def accept(dialog):
        dialogs.append(dialog)
        dialog.accept()

    page.on("dialog", accept)

    with page.expect_response("**/api/entries/*"):
        page.evaluate(
            "const b = [...document.querySelectorAll('li button')]"
            ".find((b) => b.textContent === 'Löschen');"
            "b.click(); b.click();"
        )

    expect(page.get_by_role("listitem")).to_have_count(0)
    assert asked.count("DELETE") == 1
    assert len(dialogs) == 1


def test_deleting_the_entry_in_the_open_form_keeps_what_was_typed(page: Page, program):
    add_fixed(page, program)
    page.on("dialog", lambda dialog: dialog.accept())
    page.get_by_role("button", name="Ändern").click()
    page.get_by_label("Name").fill("halb geändert")

    page.get_by_role("button", name="Löschen").click()
    expect(page.get_by_role("listitem")).to_have_count(0)
    page.get_by_role("button", name="Speichern").click()

    expect(page.get_by_role("alert")).to_have_text("Den Eintrag gibt es nicht mehr.")
    expect(page.get_by_label("Name")).to_have_value("halb geändert")


def seed(data_file: Path, titles: list[str]) -> None:
    """Fixed yearly jobs, due one day after the other in January 2099."""
    entry = {
        "kind": "maintenance",
        "note": "",
        "lead_days": 7,
        "every": [1, "years"],
        "mode": "fixed",
        "last_done": None,
    }
    entries = {
        f"e_{number:02}": entry
        | {"title": title, "anchor": f"2099-01-{number:02}"}
        | {"due": f"2099-01-{number:02}"}
        for number, title in enumerate(titles, start=1)
    }
    data_file.parent.mkdir(exist_ok=True)
    data = {"schema": 1, "list": {}, "entries": entries, "reminders": {}}
    data_file.write_text(json.dumps(data))


def double_click(page: Page, control: Locator, redrawn: Callable[[], None]) -> None:
    """Two clicks of one double click, the second after the page has redrawn."""
    box = control.bounding_box()
    assert box
    page.mouse.move(box["x"] + box["width"] / 2, box["y"] + box["height"] / 2)
    page.mouse.down()
    page.mouse.up()
    redrawn()
    page.mouse.down(click_count=2)
    page.mouse.up(click_count=2)
    # A round trip, so that what the click set off has been reported.
    page.evaluate("0")


@pytest.mark.parametrize("titles", [["Alpha", "Gamma"], ["Alpha"]])
def test_a_double_click_ticks_once(page: Page, program, data_file, titles):
    seed(data_file, titles)
    page.goto(program.start())
    asked = []
    page.on("request", lambda request: asked.append(request.url))

    double_click(
        page,
        page.get_by_role("button", name="Abhaken").first,
        lambda: expect(page.get_by_role("listitem").last).to_contain_text("2100"),
    )

    assert len([url for url in asked if url.endswith("/api/tick")]) == 1


def test_a_double_click_deletes_once(page: Page, program, data_file):
    seed(data_file, ["Alpha", "Gamma"])
    page.goto(program.start())
    dialogs = []

    def accept(dialog):
        dialogs.append(dialog)
        dialog.accept()

    page.on("dialog", accept)

    double_click(
        page,
        page.get_by_role("button", name="Löschen").first,
        lambda: expect(page.get_by_role("listitem")).to_have_count(1),
    )

    assert len(dialogs) == 1


def test_a_double_click_on_change_reaches_no_other_row(page: Page, program, data_file):
    # Enough rows that the opening form puts an earlier row under the pointer.
    page.set_viewport_size({"width": 1280, "height": 2000})
    seed(data_file, [f"Job {number:02}" for number in range(1, 29)])
    page.goto(program.start())

    double_click(
        page,
        page.get_by_role("button", name="Ändern").last,
        lambda: expect(page.get_by_label("Name")).to_be_visible(),
    )

    expect(page.get_by_label("Name")).to_have_value("Job 28")
    expect(page.get_by_role("alert")).to_have_count(0)


GONE = "Den Eintrag gibt es nicht mehr."


def test_changing_an_entry_deleted_elsewhere_says_so_and_redraws(
    page: Page, program, data_file
):
    seed(data_file, ["Alpha", "Gamma"])
    page.goto(program.start())
    expect(page.get_by_role("listitem")).to_have_count(2)
    seed(data_file, ["Alpha"])

    page.get_by_role("button", name="Ändern").last.click()

    expect(page.get_by_role("alert")).to_have_text(GONE)
    expect(page.get_by_role("listitem")).to_have_count(1)
    expect(page.get_by_label("Name")).to_be_hidden()


def test_saving_an_entry_deleted_elsewhere_says_so_and_redraws(
    page: Page, program, data_file
):
    seed(data_file, ["Alpha", "Gamma"])
    page.goto(program.start())
    page.get_by_role("button", name="Ändern").last.click()
    page.get_by_label("Name").fill("halb geändert")
    seed(data_file, ["Alpha"])

    page.get_by_role("button", name="Speichern").click()

    expect(page.get_by_role("alert")).to_have_text(GONE)
    expect(page.get_by_role("listitem")).to_have_count(1)
    expect(page.get_by_label("Name")).to_have_value("halb geändert")


@pytest.mark.parametrize("reopened", [False, True])
def test_a_late_refusal_of_a_save_is_still_shown(page: Page, program, reopened):
    add_fixed(page, program)
    held: list[Route] = []
    page.route("**/api/entries", lambda route: held.append(route))
    page.get_by_role("button", name="Neuer Eintrag").click()
    add(page, "Wartung", "   ", "2099-02-01")
    page.get_by_role("button", name="Schließen").click()
    if reopened:
        page.get_by_role("button", name="Neuer Eintrag").click()

    held[0].continue_()

    expect(page.get_by_role("alert")).to_have_text("Bitte einen Namen eingeben.")


def test_a_tick_button_works_again_after_its_write(page: Page, program):
    add_fixed(page, program)
    page.get_by_role("button", name="Abhaken").click()
    expect(page.get_by_role("listitem")).to_contain_text("28.02.2099")

    page.get_by_role("button", name="Abhaken").click()

    expect(page.get_by_role("listitem")).to_contain_text("31.03.2099")


def test_a_new_entry_after_a_change_is_added_beside_it(page: Page, program):
    add_fixed(page, program)
    page.get_by_role("button", name="Ändern").click()
    page.get_by_label("Name").fill("geändert")
    page.get_by_role("button", name="Speichern").click()
    expect(page.get_by_label("Name")).to_be_hidden()

    page.get_by_role("button", name="Neuer Eintrag").click()
    add(page, "Wartung", "zweiter", "2099-02-01")

    expect(page.get_by_role("listitem")).to_contain_text(["geändert", "zweiter"])


def test_the_buttons_of_a_row_stand_apart_and_keep_their_labels_whole(
    page: Page, program, data_file
):
    seed(data_file, ["Alpha"])
    page.goto(program.start())
    buttons = page.get_by_role("listitem").get_by_role("button")
    expect(buttons).to_have_count(3)
    page.set_viewport_size({"width": 1000, "height": 600})
    one_line = [box["height"] for b in buttons.all() if (box := b.bounding_box())]

    # from one line of buttons down to one button per line
    needed = sum(box["width"] for b in buttons.all() if (box := b.bounding_box()))
    # down to where a single button is wider than the row
    for width in range(150, 700, 10):
        page.set_viewport_size({"width": width, "height": 600})
        boxes = [box for b in buttons.all() if (box := b.bounding_box())]
        # no label breaks inside its word
        assert [box["height"] for box in boxes] == one_line, width
        room = page.get_by_role("listitem").evaluate("li => li.clientWidth")
        # two gaps of 8px between them and 16px behind the group
        if room >= needed + 32:
            assert len({box["y"] for box in boxes}) == 1, width
        for left, right in itertools.pairwise(boxes):
            if left["y"] == right["y"]:
                assert right["x"] - (left["x"] + left["width"]) >= 4, width
            else:
                assert right["y"] >= left["y"] + left["height"], width


def fill_contract(page: Page, contract_end: str, notice: str = "3") -> None:
    page.get_by_label("Art").select_option(label="Kündigungsfrist")
    page.get_by_label("Name").fill("Strom")
    page.get_by_label("Vertragsende").fill(contract_end)
    page.get_by_label("Kündigungsfrist", exact=True).fill(notice)


def add_contract(page: Page, program, contract_end: str = "2099-12-31") -> None:
    open_form(page, program)
    fill_contract(page, contract_end)
    page.get_by_role("button", name="Speichern").click()
    expect(page.get_by_role("listitem")).to_have_count(1)


def test_the_deadline_of_a_contract_is_seen_before_saving(
    page: Page, program, data_file
):
    open_form(page, program)

    fill_contract(page, "2099-12-31")

    preview = page.locator("#preview")
    expect(preview).to_be_visible()
    expect(preview).to_have_text("Kündigen bis 30.09.2099.")
    assert not data_file.exists()
    page.get_by_label("Kündigungsfrist", exact=True).fill("1")
    expect(preview).to_have_text("Kündigen bis 30.11.2099.")
    page.get_by_label("Vertragsende").fill("")
    expect(preview).to_be_hidden()
    page.get_by_label("Vertragsende").fill("2099-12-31")
    page.get_by_role("button", name="Speichern").click()

    row = page.get_by_role("listitem")
    expect(row).to_contain_text("30.11.2099")
    expect(row).to_contain_text("Kündigungsfrist")
    expect(row).not_to_contain_text("Frist verpasst")


def test_a_passed_deadline_is_called_missed_and_the_next_one_named(page: Page, program):
    open_form(page, program)
    fill_contract(page, "2099-12-31")
    # a notice and a renewal of a hundred years, so that today does not matter
    page.get_by_label("Frist in").select_option(label="Jahre")
    page.get_by_label("Kündigungsfrist", exact=True).fill("100")
    page.get_by_label("Verlängerung um", exact=True).fill("100")

    expect(page.locator("#preview")).to_have_text(
        "Frist verpasst: 31.12.1999. Nächste Frist: 31.12.2099."
    )
    page.get_by_role("button", name="Speichern").click()

    rows = page.get_by_role("listitem")
    expect(rows).to_have_count(2)
    expect(rows.first).to_contain_text("31.12.1999")
    expect(rows.first).to_contain_text("Frist verpasst")
    expect(rows.last).to_contain_text("31.12.2099")
    expect(rows.last).not_to_contain_text("Frist verpasst")


def test_each_kind_shows_only_its_own_fields(page: Page, program):
    open_form(page, program)
    expect(page.get_by_label("Erster Termin")).to_be_visible()
    expect(page.get_by_label("Vertragsende")).to_be_hidden()

    page.get_by_label("Art").select_option(label="Kündigungsfrist")

    expect(page.get_by_label("Vertragsende")).to_be_visible()
    expect(page.get_by_label("Erster Termin")).to_be_hidden()
    expect(page.get_by_label("Zählweise")).to_be_hidden()


@pytest.mark.parametrize(
    ("label", "typed", "named"),
    [
        ("Kündigungsfrist", "", "0 bis 1000"),
        ("Kündigungsfrist", "1e", "0 bis 1000"),
        ("Verlängerung um", "", "1 bis 1000"),
    ],
)
def test_a_period_that_is_no_number_is_refused_and_not_replaced(
    page: Page, program, data_file, label, typed, named
):
    open_form(page, program)
    fill_contract(page, "2099-12-31")
    field = page.get_by_label(label, exact=True)
    field.fill("")
    field.press_sequentially(typed)

    page.get_by_role("button", name="Speichern").click()

    expect(page.get_by_role("alert")).to_contain_text(named)
    assert not data_file.exists()


def test_a_contract_that_ends_is_stored_without_renewal(page: Page, program, data_file):
    open_form(page, program)
    fill_contract(page, "2099-12-31")
    page.get_by_label("Danach").select_option(label="Endet (keine Verlängerung)")
    expect(page.get_by_label("Verlängerung um", exact=True)).to_be_hidden()

    page.get_by_role("button", name="Speichern").click()

    expect(page.get_by_role("listitem")).to_have_count(1)
    [entry] = json.loads(data_file.read_text())["entries"].values()
    assert entry["renewal"] is None
    page.get_by_role("button", name="Ändern").click()
    expect(page.get_by_label("Danach")).to_have_value("no")


def test_changing_a_contract_shows_what_it_holds(page: Page, program, data_file):
    add_contract(page, program)
    page.get_by_role("button", name="Abhaken").click()
    expect(page.get_by_role("listitem")).to_contain_text("30.09.2100")

    page.get_by_role("button", name="Ändern").click()

    expect(page.get_by_label("Vertragsende")).to_have_value("2099-12-31")
    expect(page.get_by_label("Kündigungsfrist", exact=True)).to_have_value("3")
    expect(page.get_by_label("Frist in")).to_have_value("months")
    expect(page.get_by_label("Verlängerung um", exact=True)).to_have_value("1")
    expect(page.get_by_label("Verlängerung in")).to_have_value("years")
    # what is ticked is not called missed or upcoming again
    expect(page.locator("#preview")).to_have_text("Kündigen bis 30.09.2100.")
    page.get_by_label("Name").fill("Gas")
    page.get_by_role("button", name="Speichern").click()

    expect(page.get_by_role("listitem")).to_contain_text("Gas")
    expect(page.get_by_role("listitem")).to_contain_text("30.09.2100")


def test_a_late_preview_does_not_replace_a_newer_one(page: Page, program):
    open_form(page, program)
    fill_contract(page, "2099-12-31")
    preview = page.locator("#preview")
    expect(preview).to_have_text("Kündigen bis 30.09.2099.")
    held: list[Route] = []
    page.route(
        "**/api/preview",
        lambda route: held.append(route) if not held else route.continue_(),
    )
    notice = page.get_by_label("Kündigungsfrist", exact=True)
    with page.expect_request("**/api/preview"):
        notice.fill("2")
    notice.fill("1")
    expect(preview).to_have_text("Kündigen bis 30.11.2099.")

    with page.expect_response("**/api/preview"):
        held[0].continue_()
    page.evaluate("0")

    expect(preview).to_have_text("Kündigen bis 30.11.2099.")


def test_gekuendigt_takes_the_contract_off_after_asking(page: Page, program):
    add_contract(page, program)
    cancel = page.get_by_role("button", name="Gekündigt")
    asked = []

    def answer(dialog):
        asked.append(dialog.message)
        if len(asked) == 1:
            dialog.dismiss()
        else:
            dialog.accept()

    page.on("dialog", answer)
    cancel.click()
    page.reload()
    expect(page.get_by_role("listitem")).to_have_count(1)

    cancel.click()

    expect(page.get_by_role("listitem")).to_have_count(0)
    page.reload()
    expect(page.get_by_role("button", name="Neuer Eintrag")).to_be_visible()
    expect(page.get_by_role("listitem")).to_have_count(0)
    assert "Strom" in asked[0]


def test_gekuendigt_twice_at_once_asks_and_writes_once(page: Page, program):
    add_contract(page, program)
    asked = []
    page.on("request", lambda request: asked.append(request.url))
    dialogs = []

    def accept(dialog):
        dialogs.append(dialog)
        dialog.accept()

    page.on("dialog", accept)

    with page.expect_response("**/cancel"):
        page.evaluate(
            "const b = [...document.querySelectorAll('li button')]"
            ".find((b) => b.textContent === 'Gekündigt');"
            "b.click(); b.click();"
        )

    expect(page.get_by_role("listitem")).to_have_count(0)
    assert len([url for url in asked if url.endswith("/cancel")]) == 1
    assert len(dialogs) == 1


def test_one_term_is_ticked_while_the_write_of_another_runs(page: Page, program):
    open_form(page, program)
    fill_contract(page, "2099-12-31")
    page.get_by_label("Frist in").select_option(label="Jahre")
    page.get_by_label("Kündigungsfrist", exact=True).fill("100")
    page.get_by_label("Verlängerung um", exact=True).fill("100")
    page.get_by_role("button", name="Speichern").click()
    buttons = page.get_by_role("button", name="Abhaken")
    expect(buttons).to_have_count(2)
    held: list[Route] = []
    page.route("**/api/tick", lambda route: held.append(route))
    buttons.first.click()
    with page.expect_request("**/api/tick"):
        buttons.last.click()
    page.evaluate("0")

    assert len(held) == 2


def test_cancelling_a_contract_deleted_elsewhere_says_so_and_redraws(
    page: Page, program, data_file
):
    add_contract(page, program)
    seed(data_file, ["Alpha"])
    page.on("dialog", lambda dialog: dialog.accept())

    page.get_by_role("button", name="Gekündigt").click()

    expect(page.get_by_role("alert")).to_have_text(GONE)
    expect(page.get_by_role("listitem")).to_contain_text("Alpha")


def test_the_change_form_of_a_contract_opens_with_its_fields(page: Page, program):
    add_contract(page, program)
    page.reload()

    page.get_by_role("button", name="Ändern").click()

    expect(page.get_by_label("Vertragsende")).to_be_visible()
    expect(page.get_by_label("Erster Termin")).to_be_hidden()


def test_no_old_deadline_is_shown_while_the_new_one_is_asked(page: Page, program):
    open_form(page, program)
    fill_contract(page, "2099-12-31")
    preview = page.locator("#preview")
    expect(preview).to_be_visible()
    held: list[Route] = []
    page.route("**/api/preview", lambda route: held.append(route))

    with page.expect_request("**/api/preview"):
        page.get_by_label("Kündigungsfrist", exact=True).fill("1")

    expect(preview).to_be_hidden()
    held[0].continue_()
    expect(preview).to_have_text("Kündigen bis 30.11.2099.")


def test_a_contract_with_nothing_open_stays_on_the_page(page: Page, program):
    open_form(page, program)
    fill_contract(page, "2099-12-31")
    page.get_by_label("Danach").select_option(value="no")
    page.get_by_role("button", name="Speichern").click()
    page.get_by_role("button", name="Abhaken").click()

    row = page.get_by_role("listitem")
    expect(row).to_contain_text("Keine Frist offen")
    expect(row.get_by_role("button")).to_have_text(["Ändern", "Gekündigt", "Löschen"])
    page.reload()
    page.get_by_role("button", name="Ändern").click()
    expect(page.get_by_label("Name")).to_have_value("Strom")


BROKEN_WORDS = """() => {
    const broken = [];
    const row = document.querySelector("li");
    const walker = document.createTreeWalker(row, NodeFilter.SHOW_TEXT);
    for (let node = walker.nextNode(); node; node = walker.nextNode()) {
        for (const word of node.data.matchAll(/\\S+/g)) {
            const range = document.createRange();
            range.setStart(node, word.index);
            range.setEnd(node, word.index + word[0].length);
            if (range.getClientRects().length > 1) broken.push(word[0]);
        }
    }
    return broken;
}"""


def test_no_word_of_a_row_breaks_in_a_narrow_window(page: Page, program):
    add_contract(page, program)

    for width in range(320, 700, 5):
        page.set_viewport_size({"width": width, "height": 600})
        assert page.evaluate(BROKEN_WORDS) == [], width


def test_a_narrow_window_does_not_scroll_sideways(page: Page, program):
    add_contract(page, program)
    expect(page.get_by_role("listitem").get_by_role("button")).to_have_count(4)

    for width in range(250, 420, 10):
        page.set_viewport_size({"width": width, "height": 600})
        scrolled = page.evaluate("document.documentElement.scrollWidth")
        assert scrolled <= width, width
