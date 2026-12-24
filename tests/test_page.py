"""The page in a real browser against the real server, started as a program."""

import itertools
import json
import os
import re
import selectors
import shlex
import subprocess
import sys
import threading
import time
from collections.abc import Callable
from contextlib import contextmanager
from datetime import date, datetime, timedelta
from pathlib import Path

import pytest
from fake_server import write
from playwright.sync_api import APIResponse, FloatRect, Locator, Page, Route, expect

from haushalt.bridge import FakeBridge
from haushalt.dates import shift
from haushalt.household import Household, SystemClock
from haushalt.ownlist import OwnList
from haushalt.plan import countdown
from haushalt.web import create_server

ROOT = Path(__file__).parent.parent


class Program:
    def __init__(self, data_file: Path | None) -> None:
        # None: the program's own default, so HOME has to be a test's
        self.data_file = data_file
        self.run = ["-m", "haushalt"]
        self.process: subprocess.Popen | None = None

    def start(self, *options: str) -> str:
        command = [sys.executable, *self.run]
        if self.data_file is not None:
            command += ["--data", str(self.data_file)]
        self.process = subprocess.Popen(
            [*command, "--port", "0", *options],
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


def entry(page: Page, title: str) -> Locator:
    """The button of an entry, on the planner or in a list under it."""
    return page.get_by_role("listitem").filter(has_text=title).get_by_role("button")


def open_entry(page: Page, title: str) -> None:
    entry(page, title).first.click()
    expect(page.locator("#form")).to_be_visible()


def panel_button(page: Page, name: str) -> Locator:
    return page.locator("#form").get_by_role("button", name=name)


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
    add(page, "Wartung", "Rauchmelder prüfen", "2099-01-12")
    page.get_by_role("button", name="Neuer Eintrag").click()
    add(page, "Prüftermin", "TÜV", "2099-03-31")
    expect(page.get_by_role("listitem")).to_have_count(2)

    program.stop()
    page.goto(program.start())

    expect(page.get_by_role("listitem")).to_contain_text(["Rauchmelder prüfen", "TÜV"])
    expect(page.get_by_role("listitem").first).to_contain_text("Wartung")
    expect(page.get_by_role("listitem").first).to_contain_text("12.01.2099")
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


def test_everything_typed_is_saved_and_the_note_is_in_the_panel(
    page: Page, program, data_file
):
    open_form(page, program)
    page.get_by_label("Notiz").fill("im Flur")
    page.get_by_label("Wiederholung alle").fill("3")
    page.get_by_label("Einheit").select_option(label="Wochen")
    page.get_by_label("Zählweise").select_option(label="in festem Rhythmus")
    page.get_by_label("Erinnerung").fill("5")

    add(page, "Wartung", "Rauchmelder", "2027-01-12")

    open_entry(page, "Rauchmelder")
    expect(page.get_by_label("Notiz")).to_be_visible()
    expect(page.get_by_label("Notiz")).to_have_value("im Flur")
    [stored] = json.loads(data_file.read_text())["entries"].values()
    assert stored["note"] == "im Flur"
    assert stored["every"] == [3, "weeks"]
    assert stored["mode"] == "fixed"
    assert stored["lead_days"] == 5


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
    open_entry(page, "Rauchmelder")

    panel_button(page, "Abhaken").click()

    expect(page.get_by_role("listitem")).to_contain_text("28.02.2099")
    expect(page.locator("#form")).to_be_hidden()


def test_ticking_twice_at_once_ticks_once(page: Page, program):
    add_fixed(page, program)
    open_entry(page, "Rauchmelder")
    asked = []
    page.on("request", lambda request: asked.append(request.url))

    with page.expect_response("**/api/tick"):
        page.evaluate(
            "const b = document.getElementById('tick'); b.click(); b.click();"
        )

    expect(page.get_by_role("listitem")).to_contain_text("28.02.2099")
    assert len([url for url in asked if url.endswith("/api/tick")]) == 1


def test_a_tick_that_fails_is_said(page: Page, program, data_file):
    add_fixed(page, program)
    open_entry(page, "Rauchmelder")
    data_file.write_text("{ half")

    panel_button(page, "Abhaken").click()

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

    open_entry(page, "TÜV")

    expect(page.get_by_label("Name")).to_be_visible()
    expect(page.get_by_label("Art")).to_be_visible()
    expect(page.get_by_label("Art")).to_have_value("inspection")
    expect(page.get_by_label("Name")).to_have_value("TÜV")
    expect(page.get_by_label("Notiz")).to_be_visible()
    expect(page.get_by_label("Notiz")).to_have_value("im Flur")
    label = page.get_by_label("Termin", exact=True)
    expect(label).to_be_visible()
    expect(label).to_have_value("2099-01-12")
    expect(page.get_by_label("Wiederholung alle")).to_be_visible()
    expect(page.get_by_label("Wiederholung alle")).to_have_value("3")
    expect(page.get_by_label("Einheit")).to_be_visible()
    expect(page.get_by_label("Einheit")).to_have_value("weeks")
    expect(page.get_by_label("Zählweise")).to_be_visible()
    expect(page.get_by_label("Zählweise")).to_have_value("fixed")
    expect(page.get_by_label("Erinnerung")).to_be_visible()
    expect(page.get_by_label("Erinnerung")).to_have_value("5")

    page.get_by_label("Name").fill("Hauptuntersuchung")
    page.get_by_role("button", name="Speichern").click()

    expect(page.get_by_role("listitem")).to_contain_text("Hauptuntersuchung")
    expect(page.get_by_label("Name")).to_be_hidden()
    [stored] = json.loads(data_file.read_text())["entries"].values()
    assert (stored["title"], stored["note"]) == ("Hauptuntersuchung", "im Flur")


def test_an_open_form_is_not_thrown_away_by_another_action(page: Page, program):
    add_fixed(page, program)
    page.get_by_role("button", name="Neuer Eintrag").click()
    page.get_by_label("Name").fill("halb getippt")

    entry(page, "Rauchmelder").click()

    expect(page.get_by_role("alert")).to_contain_text("speichern oder schließen")
    expect(page.get_by_label("Name")).to_be_visible()
    expect(page.get_by_label("Name")).to_have_value("halb getippt")

    panel_button(page, "Schließen").click()
    open_entry(page, "Rauchmelder")
    page.get_by_label("Name").fill("halb geändert")
    page.get_by_role("button", name="Neuer Eintrag").click()

    expect(page.get_by_role("alert")).to_contain_text("speichern oder schließen")
    entry(page, "Rauchmelder").click()
    expect(page.get_by_label("Name")).to_be_visible()
    expect(page.get_by_label("Name")).to_have_value("halb geändert")

    panel_button(page, "Abhaken").click()

    expect(page.get_by_role("listitem")).to_contain_text("28.02.2099")
    expect(page.get_by_label("Name")).to_be_visible()
    expect(page.get_by_label("Name")).to_have_value("halb geändert")
    expect(page.get_by_role("status")).to_be_visible()
    expect(page.get_by_role("status")).to_have_text("Abgehakt.")
    # what is ticked is not offered a second time
    expect(panel_button(page, "Abhaken")).to_be_hidden()

    panel_button(page, "Speichern").click()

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
    entry(page, "Rauchmelder").click()
    page.get_by_role("button", name="Neuer Eintrag").click()
    page.get_by_label("Name").fill("neu getippt")

    held[0].continue_()
    expect(page.locator("body")).to_have_attribute("data-handled", "yes")

    expect(page.get_by_label("Name")).to_be_visible()
    expect(page.get_by_label("Name")).to_have_value("neu getippt")


def test_an_entry_is_deleted_after_asking(page: Page, program):
    add_fixed(page, program)
    delete = panel_button(page, "Löschen")
    asked = []

    def answer(dialog):
        asked.append(dialog.message)
        if len(asked) == 1:
            dialog.dismiss()
        else:
            dialog.accept()

    page.on("dialog", answer)
    open_entry(page, "Rauchmelder")
    delete.click()
    page.reload()
    expect(page.get_by_role("listitem")).to_have_count(1)

    open_entry(page, "Rauchmelder")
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
    open_entry(page, "Rauchmelder")

    with page.expect_response(lambda r: r.request.method == "DELETE"):
        page.evaluate(
            "const b = document.getElementById('delete'); b.click(); b.click();"
        )

    expect(page.get_by_role("listitem")).to_have_count(0)
    assert asked.count("DELETE") == 1
    assert len(dialogs) == 1


def test_deleting_the_entry_in_the_open_form_keeps_what_was_typed(page: Page, program):
    add_fixed(page, program)
    page.on("dialog", lambda dialog: dialog.accept())
    open_entry(page, "Rauchmelder")
    page.get_by_label("Name").fill("halb geändert")

    panel_button(page, "Löschen").click()
    expect(page.get_by_role("listitem")).to_have_count(0)
    expect(page.get_by_label("Name")).to_be_visible()
    expect(page.get_by_label("Name")).to_have_value("halb geändert")
    expect(page.get_by_role("status")).to_be_visible()
    expect(page.get_by_role("status")).to_have_text(GONE)
    # there is nothing to save it to
    expect(panel_button(page, "Speichern")).to_be_hidden()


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
    open_entry(page, "Alpha")
    asked = []
    page.on("request", lambda request: asked.append(request.url))

    double_click(
        page,
        panel_button(page, "Abhaken"),
        lambda: expect(page.locator("#form")).to_be_hidden(),
    )

    assert len([url for url in asked if url.endswith("/api/tick")]) == 1
    expect(page.locator("#form")).to_be_hidden()


def test_a_double_click_deletes_once(page: Page, program, data_file):
    seed(data_file, ["Alpha", "Gamma"])
    page.goto(program.start())
    open_entry(page, "Alpha")
    dialogs = []

    def accept(dialog):
        dialogs.append(dialog)
        dialog.accept()

    page.on("dialog", accept)

    double_click(
        page,
        panel_button(page, "Löschen"),
        lambda: expect(page.get_by_role("listitem")).to_have_count(1),
    )

    assert len(dialogs) == 1


def second_click(page: Page, control: Locator) -> None:
    """The second click of a double click, on whatever stands there by now."""
    box = control.bounding_box()
    assert box
    page.mouse.move(box["x"] + box["width"] / 2, box["y"] + box["height"] / 2)
    page.mouse.down(click_count=2)
    page.mouse.up(click_count=2)
    page.evaluate("0")


@pytest.mark.parametrize(
    "name", ["Abhaken", "Speichern", "Gekündigt", "Löschen", "Schließen"]
)
def test_the_second_click_of_a_double_click_presses_nothing_in_the_panel(
    page: Page, program, data_file, name
):
    # a contract has every button the panel knows
    add_contract(page, program)
    open_entry(page, "Strom")
    asked = []
    page.on("request", lambda request: asked.append(request.method))
    dialogs = []

    def dismiss(dialog):
        dialogs.append(dialog)
        dialog.dismiss()

    page.on("dialog", dismiss)

    second_click(page, panel_button(page, name))

    assert [method for method in asked if method != "GET"] == []
    assert dialogs == []
    expect(page.locator("#form")).to_be_visible()


def test_the_second_click_of_a_double_click_opens_no_panel(
    page: Page, program, data_file
):
    seed(data_file, ["Alpha"])
    page.goto(program.start())
    asked = []
    page.on("request", lambda request: asked.append(request.url))

    second_click(page, entry(page, "Alpha"))
    second_click(page, page.locator("#tiles button"))

    assert asked == []
    expect(page.locator("#form")).to_be_hidden()


GONE = "Den Eintrag gibt es nicht mehr."


def test_changing_an_entry_deleted_elsewhere_says_so_and_redraws(
    page: Page, program, data_file
):
    seed(data_file, ["Alpha", "Gamma"])
    page.goto(program.start())
    expect(page.get_by_role("listitem")).to_have_count(2)
    seed(data_file, ["Alpha"])

    entry(page, "Gamma").click()

    expect(page.get_by_role("alert")).to_have_text(GONE)
    expect(page.get_by_role("listitem")).to_have_count(1)
    expect(page.get_by_label("Name")).to_be_hidden()


def test_saving_an_entry_deleted_elsewhere_says_so_and_redraws(
    page: Page, program, data_file
):
    seed(data_file, ["Alpha", "Gamma"])
    page.goto(program.start())
    open_entry(page, "Gamma")
    page.get_by_label("Name").fill("halb geändert")
    seed(data_file, ["Alpha"])

    page.get_by_role("button", name="Speichern").click()

    expect(page.get_by_role("alert")).to_have_text(GONE)
    expect(page.get_by_role("listitem")).to_have_count(1)
    expect(page.get_by_label("Name")).to_be_visible()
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
    open_entry(page, "Rauchmelder")
    panel_button(page, "Abhaken").click()
    expect(page.get_by_role("listitem")).to_contain_text("28.02.2099")

    open_entry(page, "Rauchmelder")
    panel_button(page, "Abhaken").click()

    expect(page.get_by_role("listitem")).to_contain_text("31.03.2099")


def test_a_new_entry_after_a_change_is_added_beside_it(page: Page, program):
    add_fixed(page, program)
    open_entry(page, "Rauchmelder")
    page.get_by_label("Name").fill("geändert")
    page.get_by_role("button", name="Speichern").click()
    expect(page.get_by_label("Name")).to_be_hidden()

    page.get_by_role("button", name="Neuer Eintrag").click()
    add(page, "Wartung", "zweiter", "2099-02-01")

    expect(page.get_by_role("listitem")).to_contain_text(["geändert", "zweiter"])


def test_the_buttons_of_the_panel_stand_apart_and_keep_their_labels_whole(
    page: Page, program
):
    add_contract(page, program)
    open_entry(page, "Strom")
    buttons = page.locator("#form").get_by_role("button")
    expect(buttons).to_have_count(5)
    one_line = [box["height"] for b in buttons.all() if (box := b.bounding_box())]

    # down to where the panel is hardly wider than its widest button
    for width in range(150, 700, 10):
        page.set_viewport_size({"width": width, "height": 900})
        boxes = [box for b in buttons.all() if (box := b.bounding_box())]
        # no label breaks inside its word
        assert [box["height"] for box in boxes] == one_line, width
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

    expect(page.locator("#preview")).to_be_visible()
    expect(page.locator("#preview")).to_have_text(
        "Frist verpasst: 31.12.1999. Nächste Frist: 31.12.2099."
    )
    page.get_by_role("button", name="Speichern").click()

    rows = page.get_by_role("listitem")
    expect(rows).to_have_count(2)
    expect(rows.first).to_contain_text("31.12.1999")
    expect(rows.first).to_contain_text("Frist verpasst")
    expect(rows.first.get_by_text("Frist verpasst", exact=True)).to_be_visible()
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
    [stored] = json.loads(data_file.read_text())["entries"].values()
    assert stored["renewal"] is None
    open_entry(page, "Strom")
    expect(page.get_by_label("Danach")).to_be_visible()
    expect(page.get_by_label("Danach")).to_have_value("no")


def test_changing_a_contract_shows_what_it_holds(page: Page, program, data_file):
    add_contract(page, program)
    open_entry(page, "Strom")
    panel_button(page, "Abhaken").click()
    expect(page.get_by_role("listitem")).to_contain_text("30.09.2100")

    open_entry(page, "Strom")

    expect(page.get_by_label("Vertragsende")).to_be_visible()
    expect(page.get_by_label("Vertragsende")).to_have_value("2099-12-31")
    expect(page.get_by_label("Kündigungsfrist", exact=True)).to_be_visible()
    expect(page.get_by_label("Kündigungsfrist", exact=True)).to_have_value("3")
    expect(page.get_by_label("Frist in")).to_be_visible()
    expect(page.get_by_label("Frist in")).to_have_value("months")
    expect(page.get_by_label("Verlängerung um", exact=True)).to_be_visible()
    expect(page.get_by_label("Verlängerung um", exact=True)).to_have_value("1")
    expect(page.get_by_label("Verlängerung in")).to_be_visible()
    expect(page.get_by_label("Verlängerung in")).to_have_value("years")
    # what is ticked is not called missed or upcoming again
    expect(page.locator("#preview")).to_be_visible()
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
    cancel = panel_button(page, "Gekündigt")
    asked = []

    def answer(dialog):
        asked.append(dialog.message)
        if len(asked) == 1:
            dialog.dismiss()
        else:
            dialog.accept()

    page.on("dialog", answer)
    open_entry(page, "Strom")
    cancel.click()
    page.reload()
    expect(page.get_by_role("listitem")).to_have_count(1)

    open_entry(page, "Strom")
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
    open_entry(page, "Strom")

    with page.expect_response("**/cancel"):
        page.evaluate(
            "const b = document.getElementById('cancel'); b.click(); b.click();"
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
    buttons = entry(page, "Strom")
    expect(buttons).to_have_count(2)
    held: list[Route] = []
    page.route("**/api/tick", lambda route: held.append(route))
    buttons.first.click()
    panel_button(page, "Abhaken").click()
    buttons.last.click()
    # the panel now speaks of the other term
    expect(page.locator("#facts")).to_be_visible()
    expect(page.locator("#facts")).to_contain_text("31.12.2099")
    with page.expect_request("**/api/tick"):
        panel_button(page, "Abhaken").click()
    page.evaluate("0")

    assert len(held) == 2


def test_cancelling_a_contract_deleted_elsewhere_says_so_and_redraws(
    page: Page, program, data_file
):
    add_contract(page, program)
    open_entry(page, "Strom")
    seed(data_file, ["Alpha"])
    page.on("dialog", lambda dialog: dialog.accept())
    panel_button(page, "Gekündigt").click()

    expect(page.get_by_role("alert")).to_have_text(GONE)
    expect(page.locator("#form")).to_be_hidden()
    expect(page.get_by_role("listitem")).to_contain_text("Alpha")


def test_the_change_form_of_a_contract_opens_with_its_fields(page: Page, program):
    add_contract(page, program)
    page.reload()

    open_entry(page, "Strom")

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
    open_entry(page, "Strom")
    panel_button(page, "Abhaken").click()

    row = page.get_by_role("listitem")
    expect(row).to_be_visible()
    # the heading says it, so no row does
    expect(page.get_by_role("heading", name="Keine Frist offen")).to_be_visible()
    expect(row).to_contain_text("Strom")
    expect(row).not_to_contain_text("Keine Frist offen")
    page.reload()
    open_entry(page, "Strom")
    expect(page.get_by_label("Name")).to_be_visible()
    expect(page.get_by_label("Name")).to_have_value("Strom")
    expect(page.locator("#facts")).to_be_visible()
    expect(page.locator("#facts")).to_have_text("Kündigungsfrist · Keine Frist offen")
    for name in ("Speichern", "Gekündigt", "Löschen", "Schließen"):
        expect(panel_button(page, name)).to_be_visible()
    expect(panel_button(page, "Abhaken")).to_be_hidden()


BROKEN_WORDS = """() => {
    const broken = [];
    for (const control of document.querySelectorAll("button")) {
        const walker = document.createTreeWalker(control, NodeFilter.SHOW_TEXT);
        for (let node = walker.nextNode(); node; node = walker.nextNode()) {
            for (const word of node.data.matchAll(/\\S+/g)) {
                const range = document.createRange();
                range.setStart(node, word.index);
                range.setEnd(node, word.index + word[0].length);
                const tops = [...range.getClientRects()].map((r) => r.top);
                if (new Set(tops).size > 1) broken.push(word[0]);
            }
        }
    }
    return broken;
}"""


def test_no_word_on_a_button_breaks_in_a_narrow_window(page: Page, program):
    add_contract(page, program)

    for width in range(320, 700, 5):
        page.set_viewport_size({"width": width, "height": 600})
        assert page.evaluate(BROKEN_WORDS) == [], width


def test_a_narrow_window_does_not_scroll_sideways(page: Page, program):
    add_contract(page, program)
    expect(entry(page, "Strom")).to_be_visible()

    for width in range(250, 420, 10):
        page.set_viewport_size({"width": width, "height": 600})
        scrolled = page.evaluate("document.documentElement.scrollWidth")
        assert scrolled <= width, width
    # also with the panel open
    open_entry(page, "Strom")
    assert page.evaluate("document.documentElement.scrollWidth") <= width
    box = page.locator("#form").bounding_box()
    assert box and box["x"] >= 0 and box["x"] + box["width"] <= width


def dated(data_file: Path, *jobs: tuple[str, date]) -> None:
    """Store one yearly job per (name, date)."""
    seed(data_file, [title for title, _ in jobs])
    data = json.loads(data_file.read_text())
    for stored, (_, due) in zip(data["entries"].values(), jobs, strict=True):
        stored["due"] = stored["anchor"] = due.isoformat()
    data_file.write_text(json.dumps(data))


def next_month(day: int) -> date:
    return (date.today().replace(day=1) + timedelta(days=32)).replace(day=day)


def box_of(control: Locator) -> FloatRect:
    box = control.bounding_box()
    assert box
    return box


def style(control: Locator, name: str) -> str:
    return control.evaluate(f"(e) => getComputedStyle(e).{name}")


def test_the_tiles_show_the_next_four_dates_with_the_countdown_over_the_name(
    page: Page, program, data_file
):
    today = date.today()
    days = [("fünf", 90), ("eins", 1), ("vier", 70), ("zwei", 2), ("drei", 40)]
    dated(data_file, *[(name, today + timedelta(days=n)) for name, n in days])

    page.goto(program.start())

    tiles = page.locator("#tiles button")
    expect(tiles).to_have_count(4)
    expect(tiles).to_contain_text(["eins", "zwei", "drei", "vier"])
    for shown in tiles.all():
        expect(shown).to_be_visible()
    countdown = tiles.first.get_by_text("morgen")
    name = tiles.first.get_by_text("eins")
    expect(countdown).to_be_visible()
    expect(name).to_be_visible()
    assert style(countdown, "fontSize") == "24px"
    assert box_of(countdown)["y"] + box_of(countdown)["height"] <= box_of(name)["y"]
    boxes = [box_of(tile) for tile in tiles.all()]
    assert len({box["y"] for box in boxes}) == 1
    page.set_viewport_size({"width": 800, "height": 700})
    boxes = [box_of(tile) for tile in tiles.all()]
    assert len({box["y"] for box in boxes}) == 2
    assert len({box["x"] for box in boxes}) == 2


MONTHS = [
    "Januar",
    "Februar",
    "März",
    "April",
    "Mai",
    "Juni",
    "Juli",
    "August",
    "September",
    "Oktober",
    "November",
    "Dezember",
]


def test_the_planner_shows_twelve_months_from_the_current_one(
    page: Page, program, data_file
):
    seed(data_file, ["Alpha"])

    page.goto(program.start())

    today = date.today()
    expected = [
        f"{MONTHS[(today.month - 1 + n) % 12]} {today.year + (today.month - 1 + n) // 12}"
        for n in range(12)
    ]
    names = page.locator("#planner .month-name")
    expect(names).to_have_text(expected)
    days = page.locator("#days span")
    expect(days).to_have_text([str(day) for day in range(1, 32)])
    for shown in [*names.all(), *days.all()]:
        expect(shown).to_be_visible()
    for width in (1280, 600):
        page.set_viewport_size({"width": width, "height": 800})
        assert box_of(page.locator("#days"))["width"] >= 960, width
    expect(page.locator("#legend")).to_be_visible()
    expect(page.locator("#legend")).to_contain_text("dringend")
    expect(page.locator("#legend")).to_contain_text("überfällig")


def test_an_entry_marks_only_its_day_and_today_is_a_white_line(
    page: Page, program, data_file
):
    dated(data_file, ("Alpha", next_month(12)))

    page.goto(program.start())

    mark = entry(page, "Alpha").locator(".mark")
    expect(mark).to_be_visible()
    expect(mark).to_have_text("12")
    day = box_of(page.locator("#days span").nth(11))
    assert abs(box_of(mark)["x"] - day["x"]) <= 1
    assert abs(box_of(mark)["width"] - day["width"]) <= 1
    name = entry(page, "Alpha").get_by_text("Alpha")
    assert box_of(name)["x"] >= box_of(mark)["x"] + box_of(mark)["width"]
    line = page.locator(".today")
    expect(line).to_have_count(1)
    expect(line).to_be_visible()
    assert style(line, "backgroundColor") == "rgb(255, 255, 255)"
    today = box_of(page.locator("#days span").nth(date.today().day - 1))
    assert abs(box_of(line)["x"] - today["x"]) <= 1
    first = box_of(page.locator("#planner .track").first)
    assert box_of(line)["y"] >= first["y"] - 1
    assert (
        box_of(line)["y"] + box_of(line)["height"] <= first["y"] + first["height"] + 1
    )


OVERDUE, URGENT, MUTED = "rgb(229, 72, 77)", "rgb(242, 179, 61)", "rgb(38, 46, 58)"


def test_overdue_is_red_urgent_is_yellow_the_rest_muted_and_nothing_moves(
    page: Page, program, data_file
):
    today = date.today()
    dated(
        data_file,
        ("alt", today - timedelta(days=1)),
        ("bald", today + timedelta(days=14)),
        ("später", today + timedelta(days=15)),
    )

    page.goto(program.start())

    for title, colour in [("alt", OVERDUE), ("bald", URGENT), ("später", MUTED)]:
        mark = entry(page, title).locator(".mark")
        expect(mark).to_be_visible()
        assert style(mark, "backgroundColor") == colour, title
        tile = page.locator("#tiles button").filter(has_text=title)
        assert style(tile, "backgroundColor") == colour, title
    moving = page.evaluate(
        "[...document.querySelectorAll('*')].filter((e) => {"
        "const s = getComputedStyle(e);"
        "return s.animationName !== 'none' || s.transitionDuration !== '0s';"
        "}).length"
    )
    assert moving == 0


def test_a_month_with_three_dates_has_a_bold_white_count(
    page: Page, program, data_file
):
    dated(data_file, *[(name, next_month(n)) for name, n in [("a", 2), ("b", 9)]])
    page.goto(program.start())
    count = page.locator("#planner .count").nth(1)
    expect(count).to_be_visible()
    expect(count).to_have_text("2")
    plain = (style(count, "color"), style(count, "fontWeight"))

    dated(data_file, *[(name, next_month(n)) for name, n in zip("abc", (2, 9, 16))])
    page.reload()

    expect(count).to_be_visible()
    expect(count).to_have_text("3")
    expect(count).to_be_visible()
    assert plain == ("rgb(143, 155, 171)", "400")
    assert (style(count, "color"), style(count, "fontWeight")) == (
        "rgb(255, 255, 255)",
        "700",
    )


def overlapping(boxes: list[FloatRect]) -> bool:
    return any(
        a["x"] < b["x"] + b["width"]
        and b["x"] < a["x"] + a["width"]
        and a["y"] < b["y"] + b["height"]
        and b["y"] < a["y"] + a["height"]
        for a, b in itertools.combinations(boxes, 2)
    )


def test_entries_that_would_overlap_stand_in_lines_of_their_own(
    page: Page, program, data_file
):
    long = "Heizung warten und Filter wechseln"
    dated(
        data_file,
        ("erste", next_month(3)),
        ("zweite", next_month(3)),
        (long, next_month(5)),
        ("frei", next_month(20)),
        ("am Ende des Monats", next_month(28)),
    )

    page.goto(program.start())

    items = page.locator("#planner li")
    expect(items).to_have_count(5)
    for width in (1280, 1900, 800):
        page.set_viewport_size({"width": width, "height": 900})
        # the page lays the lines out anew after the size has changed
        page.evaluate(
            "new Promise((r) => requestAnimationFrame(() => requestAnimationFrame(r)))"
        )
        boxes = [box_of(item) for item in items.all()]
        assert not overlapping(boxes), width
        assert boxes[0]["y"] != boxes[1]["y"], width
        # the long name reaches back to day 3 only while the days are narrow
        if width < 1900:
            assert len({box["y"] for box in boxes[:3]}) == 3, width
        # what has room shares the first line
        assert boxes[3]["y"] == boxes[0]["y"], width
        track = box_of(page.locator("#planner .track").nth(1))
        for box in boxes:
            assert box["x"] >= track["x"] - 1, width
            assert box["x"] + box["width"] <= track["x"] + track["width"] + 1, width
            assert box["y"] + box["height"] <= track["y"] + track["height"] + 1, width
    # near the month's end the name stands left of the day
    last = entry(page, "am Ende des Monats")
    name, mark = last.get_by_text("am Ende"), last.locator(".mark")
    assert box_of(name)["x"] + box_of(name)["width"] <= box_of(mark)["x"]
    day = box_of(page.locator("#days span").nth(27))
    assert abs(box_of(mark)["x"] - day["x"]) <= 1


@pytest.mark.parametrize("where", ["#planner li button", "#tiles button"])
def test_a_click_opens_the_panel_with_what_the_entry_holds_and_escape_closes_it(
    page: Page, program, data_file, where
):
    due = next_month(12)
    dated(data_file, ("Alpha", due))
    page.goto(program.start())

    page.locator(where).click()

    panel = page.locator("#form")
    expect(panel).to_be_visible()
    expect(panel.get_by_role("heading")).to_have_text("Alpha")
    facts = page.locator("#facts")
    expect(facts).to_be_visible()
    expect(facts).to_contain_text("Wartung")
    expect(facts).to_contain_text(f"in {(due - date.today()).days} Tagen")
    expect(facts).to_contain_text(due.strftime("%d.%m.%Y"))
    expect(page.get_by_label("Name")).to_be_visible()
    expect(page.get_by_label("Name")).to_have_value("Alpha")
    expect(page.get_by_label("Termin", exact=True)).to_be_visible()
    expect(page.get_by_label("Termin", exact=True)).to_have_value(due.isoformat())
    for name in ("Abhaken", "Speichern", "Löschen", "Schließen"):
        expect(panel_button(page, name)).to_be_visible()
    expect(panel_button(page, "Gekündigt")).to_be_hidden()
    assert style(panel, "position") == "fixed"
    assert style(panel, "backgroundColor") == "rgb(255, 255, 255)"
    box = box_of(panel)
    assert box["width"] == 330
    assert box["x"] + box["width"] >= 1280 - 24
    assert box["y"] <= 24

    page.keyboard.press("Escape")

    expect(panel).to_be_hidden()


def test_the_panel_of_a_new_entry_has_no_actions_of_one(page: Page, program):
    open_form(page, program)

    expect(panel_button(page, "Speichern")).to_be_visible()
    for name in ("Abhaken", "Gekündigt", "Löschen"):
        expect(panel_button(page, name)).to_be_hidden()
    page.keyboard.press("Escape")
    expect(page.locator("#form")).to_be_hidden()


def test_a_panel_taller_than_the_window_reaches_its_buttons(page: Page, program):
    add_contract(page, program)
    page.set_viewport_size({"width": 1280, "height": 400})
    open_entry(page, "Strom")

    panel_button(page, "Schließen").click()

    expect(page.locator("#form")).to_be_hidden()


def test_an_entry_more_than_twelve_months_ahead_is_seen_and_changed(
    page: Page, program, data_file
):
    seed(data_file, ["Alpha"])
    page.goto(program.start())
    expect(page.locator("#planner li")).to_have_count(0)
    expect(entry(page, "Alpha")).to_be_visible()

    open_entry(page, "Alpha")
    page.get_by_label("Name").fill("Beta")
    panel_button(page, "Speichern").click()

    expect(entry(page, "Beta")).to_be_visible()
    expect(entry(page, "Beta").get_by_text("01.01.2099")).to_be_visible()


LONG_WORDS = ["Haftpflichtversicherungsunterlagen", "Rauchwarnmelderbatterienwechsel"]


def test_a_word_too_long_for_its_button_is_cut_not_broken(
    page: Page, program, data_file
):
    soon, far = LONG_WORDS
    dated(
        data_file,
        (soon, date.today() + timedelta(days=3)),
        (far, date(2099, 1, 1)),
    )
    page.goto(program.start())
    buttons = [
        page.locator("#tiles button").filter(has_text=soon),
        page.locator("#tiles button").filter(has_text=far),
        entry(page, far),
    ]

    for width in (1280, 901, 420, 375, 250):
        page.set_viewport_size({"width": width, "height": 800})
        assert page.evaluate(BROKEN_WORDS) == [], width
        assert page.evaluate("document.documentElement.scrollWidth") <= width, width
        for button, title in zip(buttons, [soon, far, far], strict=True):
            name, outer = button.locator(".name"), box_of(button)
            expect(name).to_be_visible()
            assert box_of(name)["x"] + box_of(name)["width"] <= (
                outer["x"] + outer["width"] + 1
            ), width
            assert style(name, "textOverflow") == "ellipsis", width
            expect(button).to_have_attribute("title", re.compile(title))


@pytest.mark.parametrize("new", [False, True])
def test_an_untouched_panel_gives_way_to_the_entry_clicked(
    page: Page, program, data_file, new
):
    seed(data_file, ["Alpha", "Gamma"])
    page.goto(program.start())
    if new:
        page.get_by_role("button", name="Neuer Eintrag").click()
    else:
        open_entry(page, "Alpha")

    entry(page, "Gamma").click()

    expect(page.get_by_label("Name")).to_be_visible()
    expect(page.get_by_label("Name")).to_have_value("Gamma")
    expect(page.locator("#form").get_by_role("heading")).to_have_text("Gamma")
    expect(page.get_by_role("alert")).to_be_hidden()


def test_what_was_typed_and_is_no_longer_shown_keeps_the_panel(
    page: Page, program, data_file
):
    seed(data_file, ["Alpha"])
    page.goto(program.start())
    page.get_by_role("button", name="Neuer Eintrag").click()
    page.get_by_label("Art").select_option(label="Kündigungsfrist")
    page.get_by_label("Vertragsende").fill("2099-12-31")
    page.get_by_label("Art").select_option(label="Wartung")

    entry(page, "Alpha").click()

    expect(page.get_by_role("alert")).to_contain_text("speichern oder schließen")
    page.get_by_label("Art").select_option(label="Kündigungsfrist")
    expect(page.get_by_label("Vertragsende")).to_be_visible()
    expect(page.get_by_label("Vertragsende")).to_have_value("2099-12-31")


def held_entries(page: Page) -> list[Route]:
    held: list[Route] = []
    page.route("**/api/entries/*", lambda route: held.append(route))
    return held


def test_the_entry_clicked_last_is_the_one_shown(page: Page, program, data_file):
    seed(data_file, ["Alpha", "Gamma"])
    page.goto(program.start())
    held = held_entries(page)
    entry(page, "Alpha").click()
    with page.expect_request("**/api/entries/*"):
        entry(page, "Gamma").click()
    page.evaluate("0")

    with page.expect_response("**/api/entries/*"):
        held[1].continue_()
    with page.expect_response("**/api/entries/*"):
        held[0].continue_()
    page.evaluate("new Promise((r) => setTimeout(r, 100))")

    expect(page.get_by_label("Name")).to_be_visible()
    expect(page.get_by_label("Name")).to_have_value("Gamma")


def test_typing_while_another_entry_is_fetched_is_not_thrown_away(
    page: Page, program, data_file
):
    seed(data_file, ["Alpha", "Gamma"])
    page.goto(program.start())
    open_entry(page, "Alpha")
    held = held_entries(page)
    with page.expect_request("**/api/entries/*"):
        entry(page, "Gamma").click()
    page.get_by_label("Name").fill("halb geändert")
    page.evaluate("0")

    held[0].continue_()

    expect(page.get_by_role("alert")).to_contain_text("speichern oder schließen")
    expect(page.get_by_label("Name")).to_be_visible()
    expect(page.get_by_label("Name")).to_have_value("halb geändert")


def test_a_late_tick_leaves_the_other_date_of_the_entry_on_the_panel(
    page: Page, program
):
    open_form(page, program)
    fill_contract(page, "2099-12-31")
    page.get_by_label("Frist in").select_option(label="Jahre")
    page.get_by_label("Kündigungsfrist", exact=True).fill("100")
    page.get_by_label("Verlängerung um", exact=True).fill("100")
    page.get_by_role("button", name="Speichern").click()
    terms = entry(page, "Strom")
    expect(terms).to_have_count(2)
    held: list[Route] = []
    page.route("**/api/tick", lambda route: held.append(route))
    terms.first.click()
    with page.expect_request("**/api/tick"):
        panel_button(page, "Abhaken").click()
    terms.last.click()
    expect(page.locator("#facts")).to_be_visible()
    expect(page.locator("#facts")).to_contain_text("31.12.2099")
    page.evaluate("0")

    held[0].continue_()

    expect(terms).to_have_count(1)
    expect(page.locator("#form")).to_be_visible()
    expect(page.locator("#facts")).to_be_visible()
    expect(page.locator("#facts")).to_contain_text("31.12.2099")


def test_the_date_of_an_older_overdue_entry_is_never_cut(
    page: Page, program, data_file
):
    title = "Wartung der gesamten Lüftungsanlage im Keller und auf dem Dach"
    due = date.today().replace(day=1) - timedelta(days=40)
    dated(data_file, (title, due))
    page.goto(program.start())
    button = page.locator("#planner li button")

    for width in (1280, 600):
        page.set_viewport_size({"width": width, "height": 800})
        shown = button.get_by_text(f"({due.strftime('%d.%m.%Y')})")
        expect(shown).to_be_visible()
        assert shown.evaluate("(e) => e.scrollWidth <= e.clientWidth"), width
        outer = box_of(button)
        assert box_of(shown)["x"] + box_of(shown)["width"] <= (
            outer["x"] + outer["width"] + 1
        ), width
        # the title gives way instead
        name = button.locator(".name")
        assert name.evaluate("(e) => e.scrollWidth > e.clientWidth"), width


TOPMOST = """([x, y]) => document.elementFromPoint(x, y).className"""


def test_the_today_line_covers_neither_a_name_nor_the_kind_strip(
    page: Page, program, data_file
):
    dated(data_file, ("Alpha", date.today()))
    page.goto(program.start())
    line = page.locator(".today")
    expect(line).to_be_visible()
    # so that a hit test sees it
    line.evaluate("(e) => e.style.pointerEvents = 'auto'")
    # and does not stop at the list, which paints nothing between its entries
    page.evaluate(
        "for (const e of document.querySelectorAll('.track'))"
        " e.style.pointerEvents = 'none';"
        # what paints: the parts of the buttons; laying the lines out rewrites the
        # style of the items
        "for (const e of document.querySelectorAll('.track button span'))"
        " e.style.pointerEvents = 'auto';"
    )
    mark = box_of(entry(page, "Alpha").locator(".mark"))
    middle = mark["y"] + mark["height"] / 2

    assert page.evaluate(TOPMOST, [mark["x"] + 1, middle]) == "mark"
    # in the gap under the entry nothing is in its way
    track = box_of(page.locator("#planner .track").first)
    bottom = track["y"] + track["height"] - 1
    assert page.evaluate(TOPMOST, [box_of(line)["x"] + 0.5, bottom]) == "today"
    # opaque, so that the line behind it does not run through the letters
    text = entry(page, "Alpha").locator(".name")
    assert style(text, "backgroundColor") == "rgb(32, 39, 50)"
    name = box_of(text)
    across = name["x"] + name["width"] / 2
    line.evaluate(
        "(e, x) => e.style.left = `${x - e.parentElement.getBoundingClientRect().x}px`",
        across,
    )
    assert page.evaluate(TOPMOST, [across + 0.5, middle]) == "name"


def test_the_defaults_of_the_lead_days_can_all_be_read(page: Page, program):
    open_form(page, program)

    for width in (1280, 320):
        page.set_viewport_size({"width": width, "height": 800})
        hint = page.get_by_text("Wartung 7, Prüftermin 28, Kündigungsfrist 42")
        expect(hint).to_be_visible()
        assert hint.evaluate("(e) => e.scrollWidth <= e.clientWidth"), width


def test_the_lines_of_the_months_reach_across_the_scrolled_planner(
    page: Page, program, data_file
):
    seed(data_file, ["Alpha"])
    page.set_viewport_size({"width": 600, "height": 800})
    page.goto(program.start())
    scroller = page.locator("#planner-scroll")
    expect(scroller).to_be_visible()

    full = scroller.evaluate("(e) => e.scrollWidth")

    assert full > 600
    for row in page.locator("#planner .row").all():
        assert box_of(row)["width"] >= full - 1


def test_the_entry_clicked_last_is_shown_though_the_first_answers_first(
    page: Page, program, data_file
):
    seed(data_file, ["Alpha", "Gamma"])
    page.goto(program.start())
    held = held_entries(page)
    entry(page, "Alpha").click()
    with page.expect_request("**/api/entries/*"):
        entry(page, "Gamma").click()
    page.evaluate("0")

    with page.expect_response("**/api/entries/*"):
        held[0].continue_()
    with page.expect_response("**/api/entries/*"):
        held[1].continue_()

    expect(page.get_by_label("Name")).to_be_visible()
    expect(page.get_by_label("Name")).to_have_value("Gamma")


def test_a_new_form_opened_while_an_entry_is_fetched_stays(
    page: Page, program, data_file
):
    seed(data_file, ["Alpha"])
    page.goto(program.start())
    held = held_entries(page)
    with page.expect_request("**/api/entries/*"):
        entry(page, "Alpha").click()
    page.get_by_role("button", name="Neuer Eintrag").click()

    with page.expect_response("**/api/entries/*"):
        held[0].continue_()
    page.evaluate("new Promise((r) => setTimeout(r, 100))")

    expect(page.get_by_label("Name")).to_be_visible()
    expect(page.get_by_label("Name")).to_have_value("")


def test_new_entry_over_an_untouched_panel_opens_the_empty_form(
    page: Page, program, data_file
):
    seed(data_file, ["Alpha"])
    page.goto(program.start())
    open_entry(page, "Alpha")

    page.get_by_role("button", name="Neuer Eintrag").click()

    expect(page.get_by_label("Name")).to_be_visible()
    expect(page.get_by_label("Name")).to_have_value("")
    expect(page.locator("#form").get_by_role("heading")).to_have_text("Neuer Eintrag")
    expect(page.get_by_role("alert")).to_be_hidden()


@pytest.mark.parametrize("elsewhere", [False, True])
@pytest.mark.parametrize("action", ["Löschen", "Gekündigt"])
def test_a_panel_whose_entry_is_gone_offers_no_saving(
    page: Page, program, data_file, action, elsewhere
):
    add_contract(page, program)
    open_entry(page, "Strom")
    page.get_by_label("Name").fill("halb geändert")
    page.on("dialog", lambda dialog: dialog.accept())
    if elsewhere:
        seed(data_file, ["Alpha"])

    panel_button(page, action).click()

    expect(page.get_by_role("status")).to_be_visible()
    expect(page.get_by_role("status")).to_have_text(GONE)
    expect(panel_button(page, "Speichern")).to_be_hidden()
    expect(page.get_by_label("Name")).to_be_visible()
    expect(page.get_by_label("Name")).to_be_editable()
    expect(page.get_by_label("Name")).to_have_value("halb geändert")
    # the next form saves again
    panel_button(page, "Schließen").click()
    # which of the two the wall offers depends on what is left on it
    page.get_by_role(
        "button", name=re.compile("Neuer Eintrag|Ersten Eintrag anlegen")
    ).click()
    expect(panel_button(page, "Speichern")).to_be_visible()


def test_the_today_line_is_seen_through_every_lane_of_the_month(
    page: Page, program, data_file
):
    # two of one day stand in two lanes; the older one shows its date too
    today = date.today()
    older = today.replace(day=1) - timedelta(days=40)
    dated(data_file, ("Alpha", today), ("Beta", today), ("Gamma", older))
    page.goto(program.start())
    line = page.locator(".today")
    expect(line).to_be_visible()
    # so that a hit test sees it, and not the list between its entries
    line.evaluate("(e) => e.style.pointerEvents = 'auto'")
    page.evaluate(
        "for (const e of document.querySelectorAll('.track'))"
        " e.style.pointerEvents = 'none';"
        "for (const e of document.querySelectorAll('.track button span'))"
        " e.style.pointerEvents = 'auto';"
    )
    lanes = page.locator("#planner .lanes").first
    whole = box_of(lanes)
    assert box_of(line)["height"] >= whole["height"] - 1
    rows = lanes.locator("li")
    expect(rows).to_have_count(3)
    assert len({box_of(row)["y"] for row in rows.all()}) > 1
    for row in rows.all():
        parts = row.locator("button span")
        for part in parts.all():
            expect(part).to_be_visible()
            box = box_of(part)
            across = box["x"] + box["width"] / 2
            # the line under this part, as a name reaching over today stands
            line.evaluate(
                "(e, x) => e.style.left ="
                " `${x - e.parentElement.getBoundingClientRect().x}px`",
                across,
            )
            x = box_of(line)["x"] + 0.5
            top = box_of(row)["y"]
            text = part.get_attribute("class")
            # seen above and below it, never painted over it
            assert page.evaluate(TOPMOST, [x, top + 2]) == "today", text
            bottom = top + box_of(row)["height"]
            assert page.evaluate(TOPMOST, [x, bottom - 2]) == "today", text
            assert page.evaluate(TOPMOST, [x, box["y"] + 1]) == text
            assert page.evaluate(TOPMOST, [x, box["y"] + box["height"] - 1]) == text
            # the entry line height of the spec, and the lane gives the line room
            assert box["height"] == 28, text
            assert box["y"] - top >= 5, text
            assert bottom - (box["y"] + box["height"]) >= 5, text


@pytest.fixture
def without_access(data_file):
    """The real server, with a stand-in that grants no access to Reminders."""
    bridge = FakeBridge()
    bridge.access = False
    household = Household(data_file, SystemClock(), OwnList(bridge))
    household.add(
        {
            "kind": "maintenance",
            "title": "Filter",
            "first_due": date.today().isoformat(),
            "every": [6, "months"],
            "mode": "after_completion",
        }
    )
    household.run()
    server = create_server(household, port=0)
    threading.Thread(target=server.serve_forever, args=(0.01,), daemon=True).start()
    yield household, f"http://127.0.0.1:{server.server_address[1]}/"
    server.shutdown()
    server.server_close()


def test_missing_access_is_said_and_hides_neither_planner_nor_list(
    page: Page, without_access
):
    _, address = without_access

    page.goto(address)

    expect(page.locator("#problems")).to_be_visible()
    expect(page.locator("#problems")).to_contain_text("Kein Zugriff auf Erinnerungen")
    expect(page.locator("#board")).to_be_visible()
    expect(page.get_by_role("button", name="Neuer Eintrag")).to_be_visible()
    open_entry(page, "Filter")


def test_an_entry_gone_is_said_beside_missing_access(page: Page, without_access):
    household, address = without_access
    page.goto(address)
    [item] = household.wall()["tiles"]
    household.delete(item["ref"]["entry"])

    entry(page, "Filter").first.click()

    expect(page.locator("#problems")).to_be_visible()
    expect(page.locator("#problems")).to_contain_text("Den Eintrag gibt es nicht mehr.")
    expect(page.locator("#problems")).to_contain_text("Kein Zugriff auf Erinnerungen")


HELPER_WITHOUT_ACCESS = """
import json, sys
json.load(sys.stdin)
print(json.dumps({"ok": False, "error": "no_access"}))
"""


def test_started_with_a_helper_the_server_runs_it_and_says_what_it_answers(
    page: Page, program, tmp_path
):
    # a stand-in program: the real helper would reach the person's Reminders
    helper = tmp_path / "helper"
    helper.write_text(f"#!{sys.executable}\n{HELPER_WITHOUT_ACCESS}", encoding="utf-8")
    helper.chmod(0o755)
    address = program.start("--helper", str(helper))

    for _ in range(50):
        page.goto(address)
        if page.locator("#problems").is_visible():
            break
        page.wait_for_timeout(100)

    expect(page.locator("#problems")).to_be_visible()
    expect(page.locator("#problems")).to_contain_text("Kein Zugriff auf Erinnerungen")


def test_a_copy_that_fails_is_said_on_the_page_and_the_entry_is_kept(
    page: Page, program, tmp_path
):
    page.goto(program.start("--icloud", str(tmp_path / "no iCloud Drive")))
    page.get_by_role("button", name="Ersten Eintrag anlegen").click()

    add(page, "Wartung", "Rauchmelder", "2027-01-12")

    expect(page.locator("#problems")).to_be_visible()
    expect(page.locator("#problems")).to_contain_text("Kopie in iCloud Drive")
    expect(page.get_by_role("listitem")).to_have_count(1)
    assert not (tmp_path / "no iCloud Drive").exists()


def test_each_problem_stands_alone_and_its_command_can_be_copied(
    page: Page, program, tmp_path
):
    helper = tmp_path / "helper"
    helper.write_text(f"#!{sys.executable}\n{HELPER_WITHOUT_ACCESS}", encoding="utf-8")
    helper.chmod(0o755)
    Household(program.data_file, SystemClock()).add(job("Filter", date.today()))
    address = program.start(
        "--helper", str(helper), "--icloud", str(tmp_path / "no iCloud Drive")
    )
    page.set_viewport_size({"width": 1600, "height": 900})
    said = page.locator("#problems .problem")
    for _ in range(50):
        page.goto(address)
        page.wait_for_load_state("networkidle")
        if said.count() == 2:
            break
        page.wait_for_timeout(100)

    expect(said).to_have_count(2)
    first, second = said.nth(0).bounding_box(), said.nth(1).bounding_box()
    assert first and second and second["y"] >= first["y"] + first["height"]
    command = page.locator("#problems code")
    script = ROOT / "haushalt" / "install.py"
    expect(command).to_be_visible()
    expect(command).to_have_text(
        f"{shlex.quote(sys.executable)} {shlex.quote(str(script))}"
    )
    wide = command.bounding_box()
    page.set_viewport_size({"width": 320, "height": 700})
    narrow = command.bounding_box()
    # it never breaks, so no break inside a word can pass for a space
    assert wide and narrow and narrow["height"] <= wide["height"] + 20
    assert command.evaluate("(e) => getComputedStyle(e).whiteSpace") == "pre"
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    command.click()
    assert page.evaluate("String(getSelection())") == command.text_content()


def drive_of(home: Path) -> Path:
    """Where macOS keeps iCloud Drive, under a test's own HOME."""
    root = home / "Library" / "Mobile Documents" / "com~apple~CloudDocs"
    root.mkdir(parents=True)
    return root


def test_the_server_copies_the_own_data_file_to_icloud_drive_at_start(
    monkeypatch, tmp_path
):
    monkeypatch.setenv("HOME", str(tmp_path))
    drive = drive_of(tmp_path)
    data = tmp_path / "Library" / "Application Support" / "Haushalt" / "data.json"
    Household(data, SystemClock()).add(job("Filter", date.today()))
    program = Program(None)
    try:
        program.start()
    finally:
        program.stop()

    assert (drive / "Haushalt" / "data.json").read_bytes() == data.read_bytes()


def test_a_server_on_another_data_file_leaves_icloud_drive_alone(
    page: Page, program, monkeypatch, tmp_path
):
    monkeypatch.setenv("HOME", str(tmp_path))
    drive = drive_of(tmp_path)
    page.goto(program.start())
    page.get_by_role("button", name="Ersten Eintrag anlegen").click()

    add(page, "Wartung", "Rauchmelder", "2027-01-12")

    expect(page.get_by_role("listitem")).to_have_count(1)
    assert list(drive.iterdir()) == []


@contextmanager
def serving(household: Household):
    server = create_server(household, port=0)
    threading.Thread(target=server.serve_forever, args=(0.01,), daemon=True).start()
    try:
        yield f"http://127.0.0.1:{server.server_address[1]}/"
    finally:
        server.shutdown()
        server.server_close()


def test_a_long_word_in_a_problem_wraps(page: Page, data_file):
    bridge = FakeBridge()
    household = Household(data_file, SystemClock(), OwnList(bridge))
    household.add(
        {
            "kind": "maintenance",
            "title": "Lüftungsanlage" * 12,
            "first_due": date.today().isoformat(),
            "every": [6, "months"],
            "mode": "after_completion",
        }
    )
    household.run()
    [(list_id, found)] = bridge.lists.items()
    [item] = [i for i in found["items"].values() if i["title"].startswith("Lüftung")]
    bridge.add_item(list_id, **{k: item[k] for k in ("title", "url", "notes", "due")})
    household.run()

    with serving(household) as address:
        page.set_viewport_size({"width": 600, "height": 800})
        page.goto(address)
        said = page.locator("#problems")

        expect(said).to_be_visible()
        expect(said).to_contain_text("gibt es doppelt")
        assert said.evaluate("(e) => e.scrollWidth <= e.clientWidth")


def tiles(page: Page) -> Locator:
    """The next dates, which say how far off each is."""
    return page.locator("#tiles")


def until(check: Callable[[], object], seconds: float = 5) -> None:
    deadline = time.monotonic() + seconds
    while not check():
        assert time.monotonic() < deadline, "it did not happen"
        time.sleep(0.05)


def test_a_tick_on_the_iphone_shows_in_the_open_page_without_reloading(
    page: Page, program, tmp_path
):
    reminders = tmp_path / "reminders.json"
    program.run = ["tests/fake_server.py"]
    page.clock.install()
    page.goto(program.start("--helper", str(reminders)))
    page.get_by_role("button", name="Ersten Eintrag anlegen").click()
    today = date.today()
    add(page, "Wartung", "Filter", today.isoformat())
    expect(tiles(page)).to_be_visible()
    expect(tiles(page)).to_contain_text("heute")

    def items() -> list:
        if not reminders.exists():
            return []
        lists = json.loads(reminders.read_text())["lists"].values()
        return [item for found in lists for item in found["items"].values()]

    def filters() -> list:
        return [item for item in items() if item["title"].startswith("Filter")]

    until(filters)
    page.evaluate("window.notReloaded = true")

    stored = json.loads(reminders.read_text())
    for found in stored["lists"].values():
        for item in found["items"].values():
            if item["title"].startswith("Filter"):
                item.update(completed=True, completed_on=today.isoformat())
    write(reminders, stored)

    def counted() -> bool:
        stored = json.loads(program.data_file.read_text())
        return [e["last_done"] for e in stored["entries"].values()] == [
            today.isoformat()
        ]

    until(counted)
    page.clock.run_for(61_000)

    shows_the_next_date(page, "Filter", "years")
    assert page.evaluate("window.notReloaded") is True


def shows_the_next_date(page: Page, title: str, every: str = "months") -> None:
    """The tile of a job done today says how far off the next time is."""
    today = date.today()
    tile = tiles(page).locator(".tile").filter(has_text=title)
    expect(tile.locator(".countdown")).to_be_visible()
    expect(tile.locator(".countdown")).to_have_text(
        countdown(shift(today, 6 if every == "months" else 1, every), today)
    )


def says(locator: Locator, text: str) -> None:
    expect(locator).to_be_visible()
    expect(locator).to_have_text(text)


def holds(field: Locator, value: str) -> None:
    expect(field).to_be_visible()
    expect(field).to_have_value(value)


class Calendar:
    """The clock of a household, which a test can move on."""

    def __init__(self) -> None:
        self.day = date.today()

    def today(self) -> date:
        return self.day

    def now(self) -> datetime:
        return datetime.combine(self.day, datetime.now().time())


def job(title: str, due: date, note: str = "") -> dict:
    return {
        "kind": "maintenance",
        "title": title,
        "note": note,
        "first_due": due.isoformat(),
        "every": [6, "months"],
        "mode": "after_completion",
    }


@pytest.fixture
def phone(data_file):
    """A household whose reminder can be ticked as on the iPhone."""

    class Phone:
        def __init__(self) -> None:
            self.bridge = FakeBridge()
            self.clock = Calendar()
            self.household = Household(data_file, self.clock, OwnList(self.bridge))

        def add(self, title: str, due: date | None = None) -> None:
            self.household.add(job(title, due or date.today()))
            self.household.run()

        def entry_id(self, title: str) -> str:
            wall = self.household.wall()
            [found] = [i for i in wall["tiles"] if i["title"] == title]
            return found["ref"]["entry"]

        def tick(self, title: str) -> None:
            [found] = self.bridge.lists.values()
            [item] = [
                i for i in found["items"].values() if i["title"].startswith(f"{title} ")
            ]
            item.update(completed=True, completed_on=date.today().isoformat())
            self.household.run()

    return Phone()


def come_back(page: Page) -> None:
    """Come back to the page, and wait for what it asks for then."""
    with page.expect_response("**/api/wall"):
        page.evaluate("window.dispatchEvent(new Event('focus'))")
    page.wait_for_load_state("networkidle")


def test_coming_back_to_the_page_shows_what_was_ticked_meanwhile(page: Page, phone):
    phone.add("Filter")
    with serving(phone.household) as address:
        page.goto(address)
        expect(tiles(page)).to_be_visible()
        expect(tiles(page)).to_contain_text("heute")
        phone.tick("Filter")

        come_back(page)

        shows_the_next_date(page, "Filter")


def test_a_look_for_news_keeps_what_is_typed_and_where_the_focus_is(page: Page, phone):
    phone.add("Filter")
    phone.add("Sieb")
    page.clock.install()
    with serving(phone.household) as address:
        page.goto(address)
        open_entry(page, "Sieb")
        page.get_by_label("Notiz").fill("Keller")
        entry(page, "Sieb").first.focus()
        phone.tick("Filter")

        page.clock.run_for(61_000)

        shows_the_next_date(page, "Filter")
        holds(page.get_by_label("Notiz"), "Keller")
        expect(entry(page, "Sieb").first).to_be_visible()
        expect(entry(page, "Sieb").first).to_be_focused()


def test_a_look_that_finds_nothing_new_draws_nothing_again(page: Page, phone):
    phone.add("Filter")
    page.clock.install()
    with serving(phone.household) as address:
        page.goto(address)
        expect(entry(page, "Filter").first).to_be_visible()
        # The page arranges the planner once more when its size is first
        # reported; an observer made later is told after the page's own.
        page.evaluate(
            "new Promise(done => new ResizeObserver((_, own) => {"
            " own.disconnect(); done(); })"
            ".observe(document.getElementById('days')))"
        )
        page.evaluate(
            "window.drawn = 0;"
            "new MutationObserver(list => window.drawn += list.length).observe("
            "document.body, {subtree: true, childList: true, attributes: true})"
        )
        with page.expect_response("**/api/wall"):
            page.clock.run_for(61_000)
        page.wait_for_load_state("networkidle")

        assert page.evaluate("window.drawn") == 0


def test_a_look_for_news_leaves_a_message_of_the_page_standing(page: Page, phone):
    phone.add("Filter")
    phone.add("Sieb")
    with serving(phone.household) as address:
        page.goto(address)
        page.route("**/api/entries/*", lambda r: r.fulfill(status=500, json={}))
        entry(page, "Sieb").first.click()
        says(page.locator("#problems"), "Der Eintrag lässt sich nicht lesen.")
        phone.tick("Filter")

        come_back(page)

        shows_the_next_date(page, "Filter")
        says(page.locator("#problems"), "Der Eintrag lässt sich nicht lesen.")


@pytest.mark.parametrize("news", [True, False], ids=["with news", "without news"])
def test_a_server_that_answers_again_is_not_called_silent(page: Page, phone, news):
    phone.add("Filter")
    phone.add("Sieb")
    with serving(phone.household) as address:
        # wide, so that the panel covers no other entry
        page.set_viewport_size({"width": 1600, "height": 900})
        page.goto(address)
        open_entry(page, "Filter")
        page.route("**/api/tick", lambda route: route.abort())
        panel_button(page, "Abhaken").click()
        says(page.locator("#error"), "Der Server antwortet nicht.")
        page.route("**/api/entries/*", lambda route: route.abort())
        entry(page, "Sieb").first.click()
        says(page.locator("#problems"), "Der Server antwortet nicht.")
        page.unroute("**/api/entries/*")
        if news:
            phone.tick("Sieb")

        come_back(page)

        expect(page.locator("#problems")).to_be_hidden()
        says(page.locator("#form-title"), "Filter")
        expect(page.locator("#error")).to_be_hidden()


def test_a_look_for_news_shows_what_keeps_the_server_from_reminding(page: Page, phone):
    phone.add("Filter")
    with serving(phone.household) as address:
        page.goto(address)
        expect(tiles(page)).to_be_visible()
        phone.bridge.call = lambda request: {"ok": False, "error": "no_access"}
        phone.household.run()

        come_back(page)

        expect(page.locator("#problems")).to_be_visible()
        expect(page.locator("#problems")).to_contain_text("Kein Zugriff")


def scrolled(page: Page) -> list:
    """How far the page and the planner are scrolled."""
    return page.evaluate(
        "[window.scrollY, document.getElementById('planner-scroll').scrollLeft]"
    )


@pytest.mark.parametrize(
    ("width", "height", "focused"),
    [(1440, 900, False), (500, 400, True)],
    ids=["wide", "narrow with focus"],
)
def test_a_look_for_news_keeps_the_scroll_position(
    page: Page, phone, width, height, focused
):
    for number in range(40):
        phone.add(f"Gerät {number}")
    with serving(phone.household) as address:
        page.set_viewport_size({"width": width, "height": height})
        page.goto(address)
        first = page.locator("#months button").first
        expect(first).to_be_visible()
        if focused:
            first.focus()
        page.evaluate(
            "window.scrollTo(0, document.body.scrollHeight - innerHeight - 100);"
            "document.getElementById('planner-scroll').scrollLeft = 150"
        )
        before = scrolled(page)
        assert before[0] > 100, "nothing to scroll: the test would prove nothing"
        assert not focused or before[1] > 0, "nothing to scroll sideways"
        phone.tick("Gerät 7")

        come_back(page)

        later = page.locator("#months .row").nth(6).get_by_text("Gerät 7", exact=True)
        expect(later).to_be_visible()
        assert scrolled(page) == before


def test_a_button_drawn_anew_takes_the_focus_without_scrolling(page: Page, phone):
    today = date.today()
    for number in range(20):
        phone.add(f"Gerät {number}", today - timedelta(days=40))
    with serving(phone.household) as address:
        page.set_viewport_size({"width": 500, "height": 400})
        page.goto(address)
        button = entry(page, "Gerät 0").last
        button.focus()
        page.evaluate("window.scrollTo(0, document.body.scrollHeight)")
        before = scrolled(page)
        expect(button).not_to_be_in_viewport()
        # the month is over: what is overdue moves to the new first row
        phone.clock.day = shift(today.replace(day=1), 1, "months")

        come_back(page)

        expect(button).to_be_focused()
        # the line of today went to the row that is the first one now
        expect(page.locator("#months .today")).to_have_count(1)
        expect(page.locator("#months .row").first.locator(".today")).to_have_count(1)
        assert scrolled(page)[0] == pytest.approx(before[0], abs=100)


@pytest.mark.parametrize("news", ["another is ticked", "the next day"])
def test_a_click_begun_before_a_look_still_opens_the_panel(page: Page, phone, news):
    # the later date: ticked, it leaves the tile of the other where it is
    phone.add("Filter", date.today() + timedelta(days=1))
    phone.add("Sieb")
    with serving(phone.household) as address:
        page.goto(address)
        target = tiles(page).locator("button").filter(has_text="Sieb")
        expect(target).to_be_visible()
        box = target.bounding_box()
        assert box
        page.mouse.move(box["x"] + box["width"] / 2, box["y"] + box["height"] / 2)
        page.mouse.down()
        if news == "the next day":
            phone.clock.day += timedelta(days=1)
        else:
            phone.tick("Filter")

        come_back(page)
        page.mouse.up()

        expect(page.locator("#form")).to_be_visible()
        says(page.locator("#form-title"), "Sieb")
        if news == "the next day":
            # the button that stayed opens what it stands for now
            expect(page.locator("#facts")).to_be_visible()
            expect(page.locator("#facts")).to_contain_text("gestern")


@pytest.mark.parametrize("typed", [False, True], ids=["untouched", "typed into"])
def test_an_open_panel_says_that_its_date_was_ticked(page: Page, phone, typed):
    phone.add("Filter")
    with serving(phone.household) as address:
        page.goto(address)
        open_entry(page, "Filter")
        expect(panel_button(page, "Abhaken")).to_be_visible()
        if typed:
            page.get_by_label("Notiz").fill("Keller")
        phone.tick("Filter")

        come_back(page)

        says(page.locator("#status"), "Dieser Termin ist nicht mehr offen.")
        expect(panel_button(page, "Abhaken")).to_be_hidden()
        expect(page.locator("#facts")).to_be_hidden()
        expect(panel_button(page, "Speichern")).to_be_visible()
        holds(
            page.locator("#first_due"),
            shift(date.today(), 6, "months").isoformat(),
        )
        holds(page.get_by_label("Notiz"), "Keller" if typed else "")


def test_an_open_panel_shows_current_values_and_keeps_typed_ones(page: Page, phone):
    phone.add("Filter")
    with serving(phone.household) as address:
        page.goto(address)
        open_entry(page, "Filter")
        page.get_by_label("Notiz").fill("Keller")
        due = date.today() + timedelta(days=3)
        phone.household.change(phone.entry_id("Filter"), job("Sieb", date.today()))

        come_back(page)

        says(page.locator("#form-title"), "Sieb")
        holds(page.get_by_label("Name"), "Sieb")
        holds(page.get_by_label("Notiz"), "Keller")
        expect(panel_button(page, "Abhaken")).to_be_visible()

        phone.household.change(phone.entry_id("Sieb"), job("Sieb", due))
        come_back(page)

        holds(page.locator("#first_due"), due.isoformat())
        says(page.locator("#status"), "Dieser Termin ist nicht mehr offen.")


def test_an_open_panel_says_that_its_entry_is_gone(page: Page, phone):
    phone.add("Filter")
    with serving(phone.household) as address:
        page.goto(address)
        open_entry(page, "Filter")
        page.get_by_label("Notiz").fill("Keller")
        phone.household.delete(phone.entry_id("Filter"))

        come_back(page)

        says(page.locator("#status"), "Den Eintrag gibt es nicht mehr.")
        for name in ("Abhaken", "Speichern", "Löschen"):
            expect(panel_button(page, name)).to_be_hidden()
        holds(page.get_by_label("Notiz"), "Keller")


def test_the_stand_in_server_starts_only_with_a_data_file_of_its_own(tmp_path):
    command = [sys.executable, "tests/fake_server.py", "--port", "0"]
    ran = subprocess.run(
        [*command, "--helper", str(tmp_path / "reminders.json")],
        cwd=ROOT,
        # where it did start, it would be on a data file of this test
        env={**os.environ, "HOME": str(tmp_path)},
        capture_output=True,
        text=True,
        timeout=10,
        check=False,
    )

    assert ran.returncode == 2
    assert "--data" in ran.stderr


def test_a_late_answer_to_a_look_does_not_undo_a_newer_write(page: Page, phone):
    phone.add("Filter")
    held: list[tuple[Route, APIResponse]] = []

    def hold(route: Route) -> None:
        held.append((route, route.fetch()))

    with serving(phone.household) as address:
        page.goto(address)
        expect(tiles(page)).to_be_visible()
        expect(tiles(page)).to_contain_text("heute")
        page.route("**/api/wall", hold)
        page.evaluate("window.dispatchEvent(new Event('focus'))")
        until_held(page, held)
        open_entry(page, "Filter")
        panel_button(page, "Abhaken").click()
        shows_the_next_date(page, "Filter")

        route, response = held[0]
        with page.expect_response("**/api/wall"):
            route.fulfill(response=response)
        page.wait_for_load_state("networkidle")

        shows_the_next_date(page, "Filter")


def until_held(page: Page, held: list) -> None:
    for _ in range(100):
        if held:
            return
        page.wait_for_timeout(50)
    raise AssertionError("the page asked for nothing")


def spoil(data_file: Path) -> str:
    """Make the data file unreadable; returns what it held."""
    held = data_file.read_text(encoding="utf-8")
    data_file.write_text("{", encoding="utf-8")
    return held


def open_with_a_note(page: Page, phone, address: str) -> None:
    page.set_viewport_size({"width": 1600, "height": 900})
    page.goto(address)
    open_entry(page, "Sieb")
    page.get_by_label("Notiz").fill("Keller")


def saves_the_note(page: Page, phone) -> None:
    """The open panel still works: it saves what was typed into it."""
    holds(page.get_by_label("Notiz"), "Keller")
    expect(page.locator("#status")).to_be_hidden()
    panel_button(page, "Speichern").click()
    expect(page.locator("#form")).to_be_hidden()
    wall = phone.household.wall()
    [sieb] = [i for i in wall["tiles"] if i["title"] == "Sieb"]
    assert phone.household.entry(sieb["ref"]["entry"])["note"] == "Keller"


def test_an_unreadable_data_file_does_not_call_the_open_entry_gone(
    page: Page, phone, data_file
):
    phone.add("Sieb")
    with serving(phone.household) as address:
        open_with_a_note(page, phone, address)
        held = spoil(data_file)

        come_back(page)

        expect(page.locator("#problems")).to_be_visible()
        expect(page.locator("#problems")).to_contain_text("nicht lesbar")
        says(page.locator("#form-title"), "Sieb")
        expect(page.locator("#status")).to_be_hidden()
        holds(page.get_by_label("Notiz"), "Keller")
        data_file.write_text(held, encoding="utf-8")

        come_back(page)

        expect(tiles(page)).to_be_visible()
        saves_the_note(page, phone)


def test_a_panel_is_refreshed_once_its_entry_can_be_read_again(page: Page, phone):
    phone.add("Sieb")
    with serving(phone.household) as address:
        open_with_a_note(page, phone, address)
        phone.tick("Sieb")
        # the wall is read, the entry a moment later is not
        page.route(
            "**/api/entries/*",
            lambda route: route.fulfill(status=409, json={}),
            times=1,
        )

        come_back(page)

        shows_the_next_date(page, "Sieb")
        expect(page.locator("#status")).to_be_hidden()

        come_back(page)

        says(page.locator("#status"), "Dieser Termin ist nicht mehr offen.")
        holds(page.get_by_label("Notiz"), "Keller")


def test_a_wall_that_cannot_be_read_says_nothing_about_the_open_date(
    page: Page, phone, data_file
):
    phone.add("Sieb")
    with serving(phone.household) as address:
        open_with_a_note(page, phone, address)
        held = spoil(data_file)
        unreadable_wall = phone.household.wall()
        data_file.write_text(held, encoding="utf-8")
        # the file was unreadable for the wall and fine right after
        page.route(
            "**/api/wall",
            lambda route: route.fulfill(json=unreadable_wall),
            times=1,
        )

        come_back(page)

        expect(page.locator("#problems")).to_contain_text("nicht lesbar")
        expect(page.locator("#status")).to_be_hidden()

        come_back(page)

        saves_the_note(page, phone)


def press_on_the_second_tile(page: Page, phone) -> tuple[str, str]:
    """Hold the button down on a tile while a look finds the one before it ticked.

    Returns the titles: the one ticked, the one pressed.
    """
    expect(tiles(page).locator(".tile")).to_have_count(2)
    ticked, pressed = tiles(page).locator(".name").all_inner_texts()
    box = box_of(tiles(page).locator(".tile").nth(1).locator("button"))
    page.mouse.move(box["x"] + box["width"] / 2, box["y"] + box["height"] / 2)
    page.mouse.down()
    phone.tick(ticked)
    come_back(page)
    # nothing is drawn under the pointer
    says(tiles(page).locator(".tile").first.locator(".countdown"), "heute")
    says(tiles(page).locator(".tile").first.locator(".name"), ticked)
    return ticked, pressed


def test_a_look_under_a_held_button_does_not_take_the_click(page: Page, phone):
    phone.add("Filter")
    phone.add("Sieb")
    with serving(phone.household) as address:
        page.goto(address)
        ticked, pressed = press_on_the_second_tile(page, phone)
        page.evaluate(
            "addEventListener('click', () => window.firstAtClick ="
            " document.querySelector('#tiles .name').textContent, true)"
        )

        page.mouse.up()

        # the click reaches the page as it was pressed
        assert page.evaluate("window.firstAtClick") == ticked
        says(page.locator("#form-title"), pressed)
        shows_the_next_date(page, ticked)


# A release outside the window arrives as `pointerup`; these are the ways a
# press ends without one.
NO_POINTERUP = {
    "pointercancel": "document.body.dispatchEvent("
    "new PointerEvent('pointercancel', {bubbles: true}))",
    "the window loses the focus": "window.dispatchEvent(new Event('blur'))",
    "the release never arrived": "document.body.dispatchEvent("
    "new PointerEvent('pointermove', {bubbles: true, buttons: 0}))",
}


@pytest.mark.parametrize("end", NO_POINTERUP)
def test_a_press_that_ends_without_a_release_does_not_hold_drawing(
    page: Page, phone, end
):
    phone.add("Filter")
    phone.add("Sieb")
    with serving(phone.household) as address:
        page.goto(address)
        ticked, _ = press_on_the_second_tile(page, phone)

        page.evaluate(NO_POINTERUP[end])

        shows_the_next_date(page, ticked)


def test_a_release_outside_the_window_draws(page: Page, phone):
    phone.add("Filter")
    phone.add("Sieb")
    with serving(phone.household) as address:
        page.goto(address)
        ticked, _ = press_on_the_second_tile(page, phone)
        page.mouse.move(-20, -20)

        page.mouse.up()

        shows_the_next_date(page, ticked)
        expect(page.locator("#form")).to_be_hidden()


def test_a_panel_is_not_refreshed_under_a_held_button(page: Page, phone):
    phone.add("Sieb")
    with serving(phone.household) as address:
        open_with_a_note(page, phone, address)
        held: list[Route] = []
        page.route("**/api/entries/*", held.append)
        phone.tick("Sieb")
        come_back_to = "window.dispatchEvent(new Event('focus'))"
        with page.expect_request("**/api/entries/*"):
            page.evaluate(come_back_to)
        while not held:
            page.wait_for_timeout(10)
        page.mouse.move(5, 5)
        page.mouse.down()
        with page.expect_response("**/api/entries/*"):
            held[0].continue_()
        page.wait_for_load_state("networkidle")
        expect(page.locator("#status")).to_be_hidden()

        page.mouse.up()

        says(page.locator("#status"), "Dieser Termin ist nicht mehr offen.")
