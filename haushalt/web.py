"""The HTTP interface and the static page, on 127.0.0.1 only."""

import json
from collections.abc import Callable
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from haushalt.household import Gone, Household, Invalid
from haushalt.store import Unreadable

# A page of another origin cannot set this header without a preflight, which
# this server never grants.
CUSTOM_HEADER = "X-Haushalt"
MAX_BODY = 64 * 1024

PAGE = Path(__file__).parent / "page"
FILES = {
    "/": ("index.html", "text/html; charset=utf-8"),
    "/app.js": ("app.js", "text/javascript; charset=utf-8"),
    "/style.css": ("style.css", "text/css; charset=utf-8"),
}


class _Server(ThreadingHTTPServer):
    def __init__(self, household: Household, port: int, instance: str | None) -> None:
        super().__init__(("127.0.0.1", port), _Handler)
        self.household = household
        # tells whoever started this server that it is the one that answers
        self.instance = instance
        self.host = f"127.0.0.1:{self.server_address[1]}"


class _Handler(BaseHTTPRequestHandler):
    server: _Server
    timeout = 30

    def log_message(self, format: str, *args: object) -> None:
        pass

    def parse_request(self) -> bool:
        """Refuse an unexpected Host, whatever the method (DNS rebinding)."""
        if not super().parse_request():
            return False
        if self.headers.get_all("Host") != [self.server.host]:
            self._refuse()
            return False
        return True

    def do_GET(self) -> None:
        household = self.server.household
        if self.path == "/api/instance":
            self._json(HTTPStatus.OK, {"instance": self.server.instance})
        elif self.path == "/api/wall":
            self._json(HTTPStatus.OK, household.wall())
        elif (entry_id := self._entry_id()) is not None:
            self._read(household, entry_id)
        elif self.path in FILES:
            name, content_type = FILES[self.path]
            self._reply(HTTPStatus.OK, content_type, (PAGE / name).read_bytes())
        else:
            self.send_error(HTTPStatus.NOT_FOUND)

    def _read(self, household: Household, entry_id: str) -> None:
        try:
            entry = household.entry(entry_id)
        except Unreadable:
            self._json(
                HTTPStatus.CONFLICT, {"error": "Die Datendatei ist nicht lesbar."}
            )
            return
        if entry is None:
            self.send_error(HTTPStatus.NOT_FOUND)
        else:
            self._json(HTTPStatus.OK, entry)

    def do_POST(self) -> None:
        if not self._may_write():
            return
        household = self.server.household
        routes = {
            "/api/entries": household.add,
            "/api/preview": household.preview,
            "/api/tick": household.tick,
        }
        action = routes.get(self.path)
        if action is not None:
            self._write(lambda: action(json.loads(self._body())))
            return
        entry_id = self._entry_id()
        if entry_id is None or not entry_id.endswith("/cancel"):
            self.send_error(HTTPStatus.NOT_FOUND)
            return

        def cancel() -> dict:
            self._body()  # read it, though it says nothing
            return household.cancel(entry_id.removesuffix("/cancel"))

        self._write(cancel)

    def do_PUT(self) -> None:
        household = self.server.household
        self._write_entry(
            lambda entry_id: household.change(entry_id, json.loads(self._body()))
        )

    def do_DELETE(self) -> None:
        self._write_entry(self.server.household.delete)

    def _write_entry(self, action: Callable[[str], dict]) -> None:
        """Run a write on the one entry the path names."""
        if not self._may_write():
            return
        entry_id = self._entry_id()
        if entry_id is None:
            self.send_error(HTTPStatus.NOT_FOUND)
            return
        self._write(lambda: action(entry_id))

    def _entry_id(self) -> str | None:
        prefix = "/api/entries/"
        if not self.path.startswith(prefix):
            return None
        return self.path.removeprefix(prefix)

    def _may_write(self) -> bool:
        if (
            self.headers.get_content_type() == "application/json"
            and self.headers.get(CUSTOM_HEADER)
            and self.headers.get_all("Origin") == [f"http://{self.server.host}"]
        ):
            return True
        self._refuse()
        return False

    def _write(self, action: Callable[[], dict]) -> None:
        try:
            answer = action()
        except Invalid as invalid:
            self._json(
                HTTPStatus.BAD_REQUEST,
                {"field": invalid.field, "error": invalid.message},
            )
        except Gone:
            self._json(
                HTTPStatus.NOT_FOUND, {"error": "Den Eintrag gibt es nicht mehr."}
            )
        except ValueError, RecursionError:
            self.send_error(HTTPStatus.BAD_REQUEST)
        except Unreadable:
            self._json(
                HTTPStatus.CONFLICT,
                {"error": "Die Datendatei ist nicht lesbar. Nichts wurde geändert."},
            )
        except OSError:
            self._json(
                HTTPStatus.INTERNAL_SERVER_ERROR,
                {"error": "Speichern ist fehlgeschlagen."},
            )
        else:
            self._json(HTTPStatus.OK, answer)

    def _body(self) -> bytes:
        length = int(self.headers.get("Content-Length", "0"))
        if not 0 <= length <= MAX_BODY:
            raise ValueError("body length out of range")
        return self.rfile.read(length)

    def _refuse(self) -> None:
        # Read what was sent, else closing the connection can lose the answer.
        try:
            self._body()
        except ValueError:
            pass
        self.send_error(HTTPStatus.FORBIDDEN)

    def _json(self, status: HTTPStatus, content: dict) -> None:
        payload = json.dumps(content, ensure_ascii=False).encode()
        self._reply(status, "application/json; charset=utf-8", payload)

    def _reply(self, status: HTTPStatus, content_type: str, payload: bytes) -> None:
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(payload)))
        self.send_header("Cache-Control", "no-store")
        self.send_header(
            "Content-Security-Policy", "default-src 'self'; frame-ancestors 'none'"
        )
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()
        self.wfile.write(payload)


def create_server(
    household: Household, port: int, instance: str | None = None
) -> ThreadingHTTPServer:
    return _Server(household, port, instance)
