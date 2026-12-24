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

## Installed outside the project

- Chromium for the tests of the page: `uv run playwright install chromium`, lands in `~/Library/Caches/ms-playwright`

## Language

language: German
language-recorded: 2026-12-24
