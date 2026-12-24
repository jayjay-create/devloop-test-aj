<!-- devloop: 0.242.0 508737215 -->
# Running the project

One process: the server, which serves the page and the HTTP interface.

    python3 -m haushalt

It needs Python 3.14 (Homebrew) and no third-party package. It listens on
`127.0.0.1:8737` and answers only requests sent to exactly that address, so
open `http://127.0.0.1:8737/`, not `localhost`. Ctrl-C ends it.

The data file is `~/Library/Application Support/Haushalt/data.json`. To try
something without touching it, start with `--data <file>`; `--port <number>`
chooses another port.

After every write, and at start, the data file is copied to the folder
`Haushalt` in iCloud Drive (`~/Library/Mobile Documents/com~apple~CloudDocs`,
which is never created). With `--data` nothing is copied unless `--icloud
<folder>` names a folder that stands for the drive. A start **without** `--data`
writes to the real drive.

## Tests

The development tools come with `uv` into `.venv/` of the project:

    uv sync
    npm ci
    uv run pytest

`make check` runs every blocking check, `make fmt-write` formats. The check of
the page code (Biome) needs Node and comes with `npm ci` into `node_modules/`.
The checks also need `gitleaks` and `osv-scanner` on the machine
(`brew install gitleaks osv-scanner`).

The tests of the page (`tests/test_page.py`) start the server themselves on a
free port with a temporary data file, and need Chromium (below). No run costs
money.

After a pull: `uv sync`, `npm ci`, and the command under "Installed outside the project"
where the version of Playwright changed. Restart a running server.

## Apple Reminders

The tool reaches Reminders through the Swift helper `helper/reminders.swift`,
on the Mac only; it needs `swiftc` (Command Line Tools or Xcode). The server
uses it only when started with `--helper <built helper>`; without that option no
reminder is written and the page says nothing about Reminders. With it, the same
process also brings the list "Haushalt (Tool)" up to date: at start, after every
write of the page and every five minutes. Each of these runs also takes over
what was ticked in that list, with the day of the tick, and the first run of a
month puts one reminder there, with an alarm, that says the tool runs and what
is due next. An open page looks for news once a minute and when its window gets
the focus. What Reminders refuses is logged with its code and message on stderr
of the server.

The helper asks for access under its own name. macOS would otherwise ask on
behalf of the app it holds responsible for the helper, which from a terminal is
the app the terminal belongs to, and it refuses without asking where that app
has no text for Reminders. So the helper first starts itself again, in the same
process, as its own responsible process, through a macOS function that is not
part of the documented interface; where that fails, it goes on without it.
`tests/test_helper_process.py` checks this on a Mac with `swiftc` and asks for
no access.

To try this without Reminders, the tests have a server that keeps the list in a
file and runs ten times a second; ticking means setting `completed` and
`completed_on` in that file. It does not start without `--data` and `--helper`,
so it never touches your data file or your helper:

    uv run python tests/fake_server.py --data <file> --port 0 --helper <file for the list>

`haushalt/install.py` builds the helper to
`~/Library/Application Support/Haushalt/reminders`, asks for access (macOS shows
a prompt that a person has to confirm; the server itself never asks), writes the
launchd agent `~/Library/LaunchAgents/de.haushalt-tool.server.plist` and puts
`Haushalt.webloc` on the Desktop. It changes the machine it runs on, so it is
run by the person, not by a check or an agent:

    python3.14 haushalt/install.py
    python3.14 haushalt/install.py --stop
    python3.14 haushalt/install.py --uninstall

The agent runs `python -m haushalt --helper <built helper>` from the project
folder, with Homebrew's Python 3.14, and logs to `~/Library/Logs/Haushalt.log`.
While it runs, port 8737 is taken: start a server by hand with `--port`. After a
pull, run the script again.

The script reports success only once the server it started answers
`GET /api/instance` with the value it passed as `--instance`.

`tests/test_install.py` runs the script with a temporary `HOME` and a `PATH`
that holds stand-ins for `swiftc` and `launchctl` only. The stand-in for
`launchctl` starts the server for real, on a free port given by the script's
hidden `--port`; the test ends it by its process id. `tests/conftest.py` gives
every test a temporary `HOME`, so that none reaches the real iCloud Drive.

With `--helper`, a data file named by `--data` writes to the real Reminders too,
into a list of its own with the same name.

The helper's test against Reminders is one the tests of the tool do not run:

    HAUSHALT_MAC_TEST=1 uv run pytest -rs tests/test_helper_mac.py

That test is skipped in every other run and in CI. The first run makes macOS ask
for access to Reminders, which a person has to confirm. It creates three lists
named `Haushalt Test <id>` in the iCloud account; no operation of the tool
removes a list, so delete them in Reminders afterwards.

## Installed outside the project

- Chromium for the tests of the page: `uv run playwright install chromium`, lands in `~/Library/Caches/ms-playwright`
- What `haushalt/install.py` puts on the machine, listed under "Apple Reminders"; `--uninstall` removes all of it but the data file, its copy and the log

## Language

language: German
language-recorded: 2026-12-24
