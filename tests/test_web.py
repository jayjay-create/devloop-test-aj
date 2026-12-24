import http.client
import json
import socketserver
import threading

import pytest
from drafts import ELECTRICITY, SMOKE_DETECTOR, items_of

from haushalt.household import Household
from haushalt.web import create_server


@pytest.fixture
def server(data_file, clock):
    server = create_server(Household(data_file, clock), port=0)
    threading.Thread(target=server.serve_forever, args=(0.01,), daemon=True).start()
    yield server
    server.shutdown()
    server.server_close()


def own_headers(server) -> dict:
    host = f"127.0.0.1:{server.server_address[1]}"
    return {
        "Host": host,
        "Origin": f"http://{host}",
        "Content-Type": "application/json",
        "X-Haushalt": "1",
    }


def call(server, method, path, headers, body=None):
    connection = http.client.HTTPConnection("127.0.0.1", server.server_port, timeout=5)
    connection.putrequest(method, path, skip_host=True, skip_accept_encoding=True)
    payload = b"" if body is None else json.dumps(body).encode()
    for name, value in headers.items():
        connection.putheader(name, value)
    if body is not None:
        connection.putheader("Content-Length", str(len(payload)))
    connection.endheaders(payload)
    response = connection.getresponse()
    content = response.read()
    connection.close()
    if response.headers.get_content_type() == "application/json":
        content = json.loads(content)
    return response.status, content


def test_an_added_entry_is_in_the_wall_and_can_be_read_back(server):
    status, wall = call(
        server, "POST", "/api/entries", own_headers(server), SMOKE_DETECTOR
    )
    assert status == 200
    assert wall["empty"] is False

    status, seen = call(server, "GET", "/api/wall", own_headers(server))
    assert (status, seen) == (200, wall)

    [item] = items_of(wall)
    status, entry = call(
        server, "GET", f"/api/entries/{item['ref']['entry']}", own_headers(server)
    )
    assert status == 200
    assert entry["title"] == "Rauchmelder prüfen"


def test_preview_answers_without_saving(server, data_file):
    status, preview = call(
        server, "POST", "/api/preview", own_headers(server), SMOKE_DETECTOR
    )

    assert (status, preview["next"]) == (200, "2027-07-12")
    assert not data_file.exists()


def test_an_invalid_draft_names_the_field(server):
    status, answer = call(
        server,
        "POST",
        "/api/entries",
        own_headers(server),
        SMOKE_DETECTOR | {"title": ""},
    )

    assert status == 400
    assert answer == {"field": "title", "error": "Bitte einen Namen eingeben."}


def test_a_write_to_an_unreadable_data_file_is_answered(server, data_file):
    data_file.parent.mkdir()
    data_file.write_text("{ half")

    status, answer = call(
        server, "POST", "/api/entries", own_headers(server), SMOKE_DETECTOR
    )

    assert status == 409
    assert "nicht lesbar" in answer["error"]
    assert data_file.read_text() == "{ half"


@pytest.mark.parametrize(
    ("header", "value"),
    [
        ("Content-Type", None),
        ("Content-Type", "text/plain"),
        ("Content-Type", "application/x-www-form-urlencoded"),
        ("X-Haushalt", None),
        ("Origin", None),
        ("Origin", "http://evil.example"),
        ("Origin", "null"),
    ],
)
def test_a_write_from_elsewhere_is_refused_and_changes_nothing(
    server, data_file, header, value
):
    headers = own_headers(server)
    if value is None:
        del headers[header]
    else:
        headers[header] = value

    status, _ = call(server, "POST", "/api/entries", headers, SMOKE_DETECTOR)

    assert status == 403
    assert not data_file.exists()


@pytest.mark.parametrize(
    ("method", "path"),
    [
        ("GET", "/"),
        ("GET", "/api/wall"),
        ("POST", "/api/entries"),
        ("OPTIONS", "/api/entries"),
    ],
)
@pytest.mark.parametrize("host", ["evil.example", "localhost:8737", None])
def test_an_unexpected_host_is_refused(server, data_file, method, path, host):
    headers = own_headers(server)
    if host is None:
        del headers["Host"]
    else:
        headers["Host"] = host
        headers["Origin"] = f"http://{host}"

    status, _ = call(
        server, method, path, headers, SMOKE_DETECTOR if method == "POST" else None
    )

    assert status == 403
    assert not data_file.exists()


@pytest.mark.parametrize("payload", [b"{ half", b"\xff", b"[1]", b""])
def test_a_body_that_is_no_draft_is_refused(server, data_file, payload):
    connection = http.client.HTTPConnection("127.0.0.1", server.server_port, timeout=5)
    connection.request("POST", "/api/entries", payload, own_headers(server))

    assert connection.getresponse().status == 400
    assert not data_file.exists()


def test_it_listens_on_the_loopback_address_only(monkeypatch, data_file, clock):
    # No socket is bound, so that a wrong address never reaches the network.
    asked = []
    monkeypatch.setattr(
        socketserver.TCPServer,
        "server_bind",
        lambda self: asked.append(self.server_address),
    )
    monkeypatch.setattr(socketserver.TCPServer, "server_activate", lambda self: None)

    create_server(Household(data_file, clock), port=8737).server_close()

    assert asked == [("127.0.0.1", 8737)]


def test_an_entry_that_cannot_be_read_is_not_called_gone(server, data_file):
    path = f"/api/entries/{add(server)['ref']['entry']}"
    data_file.write_text("{", encoding="utf-8")

    status, _ = call(server, "GET", path, own_headers(server))

    assert status == 409


@pytest.mark.parametrize(
    "path", ["/api/entries/e_none", "/nothing", "/../household.py", "/%2e%2e/web.py"]
)
def test_an_unknown_path_is_not_found(server, path):
    status, _ = call(server, "GET", path, own_headers(server))

    assert status == 404


def test_the_page_cannot_be_framed(server):
    connection = http.client.HTTPConnection("127.0.0.1", server.server_port, timeout=5)
    connection.request("GET", "/", headers=own_headers(server))
    policy = connection.getresponse().headers["Content-Security-Policy"]

    assert "frame-ancestors 'none'" in policy


def add(server) -> dict:
    """Add one entry and return its item on the wall."""
    _, wall = call(server, "POST", "/api/entries", own_headers(server), SMOKE_DETECTOR)
    [item] = items_of(wall)
    return item


def test_a_tick_answers_with_the_next_date(server):
    item = add(server)

    status, wall = call(server, "POST", "/api/tick", own_headers(server), item["ref"])

    assert status == 200
    # ticked on 2026-12-24, counted from completion, six months
    [after] = items_of(wall)
    assert after["due"] == "2027-06-24"


def test_a_tick_without_an_occurrence_is_refused(server):
    status, answer = call(server, "POST", "/api/tick", own_headers(server), {})

    assert (status, answer["field"]) == (400, "ref")


def test_a_change_answers_with_the_new_values(server):
    item = add(server)
    path = f"/api/entries/{item['ref']['entry']}"
    draft = SMOKE_DETECTOR | {"title": "Filter"}

    status, wall = call(server, "PUT", path, own_headers(server), draft)

    assert status == 200
    assert [item["title"] for item in items_of(wall)] == ["Filter"]
    _, entry = call(server, "GET", path, own_headers(server))
    assert entry["title"] == "Filter"


def test_a_change_of_an_entry_that_is_gone_is_not_found(server):
    status, answer = call(
        server, "PUT", "/api/entries/e_none", own_headers(server), SMOKE_DETECTOR
    )

    assert (status, answer) == (404, {"error": "Den Eintrag gibt es nicht mehr."})


@pytest.mark.parametrize("header", ["Content-Type", "X-Haushalt", "Origin"])
def test_a_change_from_elsewhere_is_refused(server, data_file, header):
    path = f"/api/entries/{add(server)['ref']['entry']}"
    before = data_file.read_bytes()
    headers = own_headers(server)
    del headers[header]

    status, _ = call(server, "PUT", path, headers, SMOKE_DETECTOR | {"title": "fremd"})

    assert status == 403
    assert data_file.read_bytes() == before


def test_a_delete_answers_without_the_entry(server):
    path = f"/api/entries/{add(server)['ref']['entry']}"

    status, wall = call(server, "DELETE", path, own_headers(server))

    assert (status, wall["empty"]) == (200, True)


@pytest.mark.parametrize("header", ["Content-Type", "X-Haushalt", "Origin"])
def test_a_delete_from_elsewhere_is_refused(server, data_file, header):
    path = f"/api/entries/{add(server)['ref']['entry']}"
    before = data_file.read_bytes()
    headers = own_headers(server)
    del headers[header]

    status, _ = call(server, "DELETE", path, headers)

    assert status == 403
    assert data_file.read_bytes() == before


def add_contract(server) -> str:
    """Add a contract and return the path that cancels it."""
    _, wall = call(server, "POST", "/api/entries", own_headers(server), ELECTRICITY)
    [item] = items_of(wall)
    return f"/api/entries/{item['ref']['entry']}/cancel"


def test_gekuendigt_answers_without_the_contract(server):
    path = add_contract(server)

    status, wall = call(server, "POST", path, own_headers(server), {})

    assert status == 200
    assert items_of(wall) == []


def test_a_job_cannot_be_cancelled(server):
    path = f"/api/entries/{add(server)['ref']['entry']}/cancel"

    status, answer = call(server, "POST", path, own_headers(server), {})

    assert (status, answer["field"]) == (400, "ref")


@pytest.mark.parametrize("header", ["Content-Type", "X-Haushalt", "Origin"])
def test_a_cancellation_from_elsewhere_is_refused(server, data_file, header):
    path = add_contract(server)
    before = data_file.read_bytes()
    headers = own_headers(server)
    del headers[header]

    status, _ = call(server, "POST", path, headers, {})

    assert status == 403
    assert data_file.read_bytes() == before


def test_an_entry_takes_no_post_of_its_own(server, data_file):
    path = add_contract(server).removesuffix("/cancel")
    before = data_file.read_bytes()

    status, _ = call(server, "POST", path, own_headers(server), {})

    assert status == 404
    assert data_file.read_bytes() == before
