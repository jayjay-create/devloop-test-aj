import ast
import re
import sys
from pathlib import Path

import pytest

import haushalt
from haushalt.bridge import MARKER_PATTERN
from haushalt.bridge_eventkit import EventKitBridge


def helper(tmp_path, body):
    """A program that stands where the compiled helper would."""
    path = tmp_path / "helper"
    path.write_text(f"#!{sys.executable}\nimport json, sys, time\n{body}\n")
    path.chmod(0o755)
    return path


def test_what_the_helper_wrote_to_stderr_is_in_the_answer(tmp_path):
    path = helper(tmp_path, "sys.exit('kaputt')")
    assert "kaputt" in EventKitBridge(path).call({"op": "fetch"})["message"]


def test_the_request_goes_in_and_the_answer_comes_out_as_json(tmp_path):
    echo = "print(json.dumps({'ok': True, 'got': json.load(sys.stdin)}))"
    request = {"op": "fetch", "list": "Küche"}
    answer = EventKitBridge(helper(tmp_path, echo)).call(request)
    assert answer == {"ok": True, "got": request}


@pytest.mark.parametrize(
    "body",
    [
        "sys.exit('kaputt')",
        "print('not json')",
        "print('[]')",
        "print('{\"ok\": true}'); sys.exit(1)",
        "time.sleep(5); print('{\"ok\": true}')",
        None,
    ],
    ids=["crash", "garbage", "no object", "bad exit", "hangs", "not built"],
)
def test_a_helper_that_fails_gives_an_error_answer(tmp_path, body):
    path = tmp_path / "helper" if body is None else helper(tmp_path, body)
    answer = EventKitBridge(path, timeout=1).call({"op": "fetch"})
    # one that cannot be started is a matter of its path, and is told apart
    code = "no_helper" if body is None else "failed"
    assert (answer["ok"], answer["error"]) == (False, code)


STARTERS = ("subprocess", "multiprocessing", "pty")
OS_STARTERS = ("system", "popen", "exec", "spawn", "posix_spawn", "fork")


def starts_programs(source: str) -> bool:
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Import):
            names = [alias.name for alias in node.names]
        elif isinstance(node, ast.ImportFrom):
            names = [node.module or ""]
            if node.module == "os":
                names += [f"os.{alias.name}" for alias in node.names]
        elif isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name):
            names = [f"{node.value.id}.{node.attr}"]
        else:
            continue
        for name in names:
            head, _, tail = name.partition(".")
            if head in STARTERS or (head == "os" and tail.startswith(OS_STARTERS)):
                return True
            if name.endswith("create_subprocess_exec"):
                return True
    return False


def test_only_bridge_eventkit_starts_the_helper():
    """The install script starts swiftc and launchctl; its request for access
    goes through the bridge like every other call of the helper."""
    package = Path(haushalt.__file__).parent
    starting = [
        path.name
        for path in sorted(package.rglob("*.py"))
        if starts_programs(path.read_text(encoding="utf-8"))
    ]
    assert starting == ["bridge_eventkit.py", "install.py"]
    script = (package / "install.py").read_text(encoding="utf-8")
    assert "[str(HELPER)]" not in script and "[HELPER" not in script


def test_the_helper_cannot_remove_a_list_or_many_reminders():
    """Read off the source, as CI cannot run the helper."""
    source = Path(haushalt.__file__).parent.parent / "helper" / "reminders.swift"
    code = source.read_text(encoding="utf-8")
    assert "removeCalendar" not in code
    assert code.count("saveCalendar") == 1  # creating one, so nothing is renamed
    assert code.count("store.remove(") == 1
    ops = re.search(r"let operations = \[(.*?)\]", code, re.DOTALL)
    assert ops is not None
    assert re.findall(r'"(\w+)":', ops[1]) == ["ensure_list", "fetch", "save", "remove"]


def swift() -> str:
    source = Path(haushalt.__file__).parent.parent / "helper" / "reminders.swift"
    return source.read_text(encoding="utf-8")


def test_the_helper_finds_a_list_by_its_id_only():
    """Adopting a list by name or content needs the lists to be gone through."""
    code = swift()
    assert "calendars(" not in code
    assert "defaultCalendar" not in code
    assert code.count("calendar(withIdentifier:") == 2  # ensureList and list


def test_the_helper_reads_a_marker_as_the_tool_does():
    assert f'"^{MARKER_PATTERN}$"' in swift()
    assert "item.url == nil || isMarker(item.url!.absoluteString)" in swift()


def test_the_helper_writes_only_an_item_of_the_list_that_holds_the_marker():
    check = swift().split("func ownItem(")[1].split("func ")[0]
    assert "item.calendar.calendarIdentifier == given.calendarIdentifier," in check
    assert "url.contains(marker) || notes.contains(marker)" in check
    assert 'throw Refusal(code: "not_owned")' in check
