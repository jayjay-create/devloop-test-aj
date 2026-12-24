"""The page in a real browser against the real server, started as a program."""

import re
import selectors
import subprocess
import sys
from pathlib import Path

import pytest
from playwright.sync_api import Page, expect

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
