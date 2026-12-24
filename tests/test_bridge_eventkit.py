import ast
import re
import sys
from pathlib import Path

import pytest

import haushalt
from haushalt.bridge_eventkit import EventKitBridge


def helper(tmp_path, body):
    """A program that stands where the compiled helper would."""
    path = tmp_path / "helper"
    path.write_text(f"#!{sys.executable}\nimport json, sys, time\n{body}\n")
    path.chmod(0o755)
    return path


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
        "time.sleep(5)",
        None,
    ],
    ids=["crash", "garbage", "no object", "bad exit", "hangs", "not built"],
)
def test_a_helper_that_fails_gives_an_error_answer(tmp_path, body):
    path = tmp_path / "helper" if body is None else helper(tmp_path, body)
    answer = EventKitBridge(path, timeout=1).call({"op": "fetch"})
    assert (answer["ok"], answer["error"]) == (False, "failed")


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


def test_only_bridge_eventkit_starts_a_program():
    package = Path(haushalt.__file__).parent
    starting = [
        path.name
        for path in sorted(package.rglob("*.py"))
        if starts_programs(path.read_text(encoding="utf-8"))
    ]
    assert starting == ["bridge_eventkit.py"]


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
