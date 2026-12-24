"""The install script, run as a program into a temporary home directory.

Its PATH holds stand-ins for swiftc and launchctl and nothing else, so no run
reaches the machine's own.
"""

import json
import os
import plistlib
import re
import selectors
import shutil
import subprocess
import sys
import time
from pathlib import Path

import pytest
from drafts import SMOKE_DETECTOR

from haushalt.household import Household, SystemClock

ROOT = Path(__file__).parent.parent
SCRIPT = ROOT / "haushalt" / "install.py"
LABEL = "de.haushalt-tool.server"

# Stands where the built helper would: notes each request and answers it.
HELPER = """
import json, os, sys
from pathlib import Path
request = json.load(sys.stdin)
with open(Path(os.environ["HOME"]) / "helper-requests", "a") as log:
    log.write(request["op"] + "\\n")
if request["op"] == "request_access":
    granted = os.environ.get("STUB_FAIL") != "access"
    print(json.dumps({"ok": True, "granted": granted}))
else:
    print(json.dumps({"ok": False, "error": "no_access"}))
"""

SWIFTC = """
import json, os, sys
from pathlib import Path
arguments = sys.argv[1:]
(Path(os.environ["HOME"]) / "swiftc-arguments").write_text(json.dumps(arguments))
target = Path(arguments[arguments.index("-o") + 1])
if os.environ.get("STUB_FAIL") == "swiftc":
    target.write_text("half")
    sys.exit("error: the compiler says no")
target.write_text("#!" + sys.executable + "\\n" + HELPER)
target.chmod(0o755)
"""

# Keeps whether the agent is loaded in a file, and notes each call.
LAUNCHCTL = """
import os, sys
from pathlib import Path
home = Path(os.environ["HOME"])
loaded = home / "loaded"
with open(home / "launchctl-calls", "a") as log:
    log.write(" ".join(sys.argv[1:]) + "\\n")
verb, fail = sys.argv[1], os.environ.get("STUB_FAIL")
if verb == "print":
    sys.exit(0 if loaded.exists() else 113)
if verb == fail:
    sys.exit(f"{verb} failed: 5: Input/output error")
if verb == "bootstrap" and fail == "bootstrap once":
    tried = home / "tried"
    if not tried.exists():
        tried.write_text("")
        sys.exit("Bootstrap failed: 5: Input/output error")
if verb == "bootstrap":
    if loaded.exists():
        sys.exit("Bootstrap failed: 37: already loaded")
    loaded.write_text("")
if verb == "bootout":
    loaded.unlink()
"""


class Mac:
    """A home directory with the stand-ins the script finds."""

    def __init__(self, base: Path) -> None:
        # every character XML, a shell or a path could trip over
        self.home = base / "Tom & <Jerry's> home"
        self.stubs = base / "stubs"
        brew = base / "brew"
        self.python = brew / "opt" / "python@3.14" / "bin" / "python3.14"
        for folder in (self.home, self.stubs, self.python.parent):
            folder.mkdir(parents=True)
        self.python.symlink_to(sys.executable)
        self.stub("swiftc", f"HELPER = {HELPER!r}\n{SWIFTC}")
        self.stub("launchctl", LAUNCHCTL)
        self.environment = {
            "HOME": str(self.home),
            "PATH": str(self.stubs),
            "HOMEBREW_PREFIX": str(brew),
        }
        support = self.home / "Library" / "Application Support" / "Haushalt"
        self.helper = support / "reminders"
        self.data = support / "data.json"
        self.agent = self.home / "Library" / "LaunchAgents" / f"{LABEL}.plist"
        self.link = self.home / "Desktop" / "Haushalt.webloc"

    def stub(self, name: str, body: str) -> None:
        path = self.stubs / name
        path.write_text(f"#!{sys.executable}\n{body}")
        path.chmod(0o755)

    def run(self, *options: str, fail: str = "") -> subprocess.CompletedProcess:
        assert shutil.which("launchctl", path=self.environment["PATH"]) != (
            "/bin/launchctl"
        )
        return subprocess.run(
            [sys.executable, str(SCRIPT), *options],
            env={**self.environment, "STUB_FAIL": fail},
            capture_output=True,
            text=True,
            timeout=60,
            check=False,
        )

    def install(self, fail: str = "") -> subprocess.CompletedProcess:
        ran = self.run(fail=fail)
        assert ran.returncode == 0, ran.stderr
        return ran

    def plist(self) -> dict:
        return plistlib.loads(self.agent.read_bytes())

    def noted(self, name: str) -> list[str]:
        path = self.home / name
        return path.read_text().splitlines() if path.exists() else []

    def verbs(self) -> list[str]:
        """What launchctl was told to do, without the looking."""
        calls = [line.split()[0] for line in self.noted("launchctl-calls")]
        return [verb for verb in calls if verb != "print"]


@pytest.fixture
def mac(tmp_path):
    return Mac(tmp_path)


def test_the_agent_names_the_interpreter_absolutely_and_is_kept_alive(mac):
    mac.install()

    agent = mac.plist()
    program = agent["ProgramArguments"]
    assert program[0] == str(mac.python)
    assert os.path.isabs(program[0])
    assert program[1:] == ["-m", "haushalt", "--helper", str(mac.helper)]
    assert agent["RunAtLoad"] is True
    assert agent["KeepAlive"] is True
    assert agent["Label"] == LABEL
    assert agent["WorkingDirectory"] == str(ROOT)
    log = str(mac.home / "Library" / "Logs" / "Haushalt.log")
    assert agent["StandardOutPath"] == agent["StandardErrorPath"] == log


def test_the_helper_is_built_with_its_usage_text_and_asks_for_access(mac):
    mac.install()

    arguments = json.loads((mac.home / "swiftc-arguments").read_text())
    assert str(ROOT / "helper" / "reminders.swift") in arguments
    assert arguments[-2:] == ["-Xlinker", str(ROOT / "helper" / "Info.plist")]
    assert "__info_plist" in arguments
    assert mac.noted("helper-requests") == ["request_access"]
    assert mac.helper.is_file()


def test_the_file_on_the_desktop_opens_the_page(mac):
    mac.install()

    link = plistlib.loads(mac.link.read_bytes())
    assert link == {"URL": "http://127.0.0.1:8737/"}


def test_the_agent_starts_the_server_with_the_helper_as_it_is_written(mac):
    """As launchd would: its own arguments and folder, next to no environment."""
    mac.install()
    drive = mac.home / "Library" / "Mobile Documents" / "com~apple~CloudDocs"
    drive.mkdir(parents=True)
    Household(mac.data, SystemClock()).add(SMOKE_DETECTOR)
    agent = mac.plist()

    server = subprocess.Popen(
        [*agent["ProgramArguments"], "--port", "0"],
        cwd=agent["WorkingDirectory"],
        env={"HOME": str(mac.home), "PATH": "/usr/bin:/bin"},
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        text=True,
    )
    try:
        assert server.stdout is not None
        with selectors.DefaultSelector() as selector:
            selector.register(server.stdout, selectors.EVENT_READ)
            assert selector.select(timeout=10), "the server said nothing"
        assert re.search(r"http://127\.0\.0\.1:\d+/", server.stdout.readline())
        for _ in range(100):
            if "ensure_list" in mac.noted("helper-requests"):
                break
            time.sleep(0.05)
    finally:
        server.terminate()
        server.wait(timeout=10)
        assert server.stdout is not None
        server.stdout.close()

    assert "ensure_list" in mac.noted("helper-requests")
    assert (drive / "Haushalt" / "data.json").read_bytes() == mac.data.read_bytes()


def test_a_second_run_keeps_the_data_and_replaces_the_agent(mac):
    mac.install()
    Household(mac.data, SystemClock()).add(SMOKE_DETECTOR)
    held = mac.data.read_bytes()
    (mac.home / "launchctl-calls").unlink()

    mac.install()

    assert mac.data.read_bytes() == held
    assert mac.verbs() == ["bootout", "bootstrap"]
    domain = f"gui/{os.getuid()}"
    calls = mac.noted("launchctl-calls")
    assert f"bootout {domain}/{LABEL}" in calls
    assert f"bootstrap {domain} {mac.agent}" in calls


def test_a_start_that_is_too_early_is_tried_again(mac):
    mac.install(fail="bootstrap once")

    assert mac.verbs() == ["bootstrap", "bootstrap"]


@pytest.mark.parametrize(
    ("fail", "said"),
    [
        ("swiftc", ["Hilfsprogramm", "the compiler says no"]),
        ("access", ["Datenschutz & Sicherheit → Erinnerungen", "noch einmal"]),
    ],
)
def test_a_failed_step_is_said_and_nothing_after_it_happens(mac, fail, said):
    ran = mac.run(fail=fail)

    assert ran.returncode == 1
    for part in said:
        assert part in ran.stderr
    assert "Traceback" not in ran.stderr
    assert not mac.agent.exists()
    assert not mac.link.exists()
    assert mac.verbs() == []


def test_a_build_that_fails_keeps_the_helper_there_was(mac):
    mac.install()
    built = mac.helper.read_bytes()
    (mac.home / "launchctl-calls").unlink()

    ran = mac.run(fail="swiftc")

    assert ran.returncode == 1
    assert mac.helper.read_bytes() == built
    assert [path.name for path in mac.helper.parent.iterdir()] == ["reminders"]
    assert mac.verbs() == []


@pytest.mark.parametrize(
    ("fail", "said"),
    [("bootstrap", "Starten"), ("bootout", "Anhalten")],
)
def test_what_launchctl_refuses_is_said(mac, fail, said):
    mac.install()
    mac.link.unlink()

    ran = mac.run(fail=fail)

    assert ran.returncode == 1
    assert said in ran.stderr
    assert "Input/output error" in ran.stderr
    assert "Traceback" not in ran.stderr
    assert not mac.link.exists()


@pytest.mark.parametrize(
    ("missing", "said"),
    [("swiftc", "xcode-select --install"), ("launchctl", "macOS")],
)
def test_a_missing_program_is_said_before_anything_is_done(mac, missing, said):
    (mac.stubs / missing).unlink()

    ran = mac.run()

    assert ran.returncode == 1
    assert said in ran.stderr
    assert "Traceback" not in ran.stderr
    assert list(mac.home.iterdir()) == []


def test_a_file_that_cannot_be_written_is_said(mac):
    (mac.home / "Library").mkdir()
    (mac.home / "Library" / "LaunchAgents").write_text("a file, not a folder")

    ran = mac.run()

    assert ran.returncode == 1
    assert "LaunchAgents" in ran.stderr
    assert "Traceback" not in ran.stderr
    assert mac.verbs() == []


@pytest.mark.parametrize(
    "held",
    [plistlib.dumps({"URL": "https://example.org/"}), b"my own notes"],
    ids=["another address", "no link at all"],
)
def test_another_file_of_that_name_on_the_desktop_is_left_alone(mac, held):
    mac.link.parent.mkdir()
    mac.link.write_bytes(held)

    ran = mac.run()

    assert ran.returncode == 1
    assert "Haushalt.webloc" in ran.stderr
    assert mac.link.read_bytes() == held

    assert mac.run("--uninstall").returncode == 0
    assert mac.link.read_bytes() == held


def test_stop_ends_the_server_and_removes_nothing(mac):
    mac.install()
    (mac.home / "launchctl-calls").unlink()

    ran = mac.run("--stop")

    assert ran.returncode == 0, ran.stderr
    assert mac.verbs() == ["bootout"]
    assert mac.agent.exists()
    assert mac.link.exists()
    assert mac.helper.exists()
    assert mac.run("--stop").returncode == 0  # nothing runs: nothing to do


def test_uninstall_removes_the_tool_and_keeps_the_data(mac):
    mac.install()
    Household(mac.data, SystemClock()).add(SMOKE_DETECTOR)
    held = mac.data.read_bytes()
    (mac.home / "launchctl-calls").unlink()

    ran = mac.run("--uninstall")

    assert ran.returncode == 0, ran.stderr
    assert mac.verbs() == ["bootout"]
    assert not mac.agent.exists()
    assert not mac.link.exists()
    assert not mac.helper.exists()
    assert mac.data.read_bytes() == held
    assert str(mac.data) in ran.stdout


def test_uninstall_stops_where_the_server_cannot_be_ended(mac):
    mac.install()

    ran = mac.run("--uninstall", fail="bootout")

    assert ran.returncode == 1
    assert mac.agent.exists()
    assert mac.helper.exists()
