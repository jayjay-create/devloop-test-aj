"""The install script, run as a program into a temporary home directory.

Its PATH holds stand-ins for swiftc and launchctl and nothing else, so no run
reaches the machine's own.
"""

import json
import os
import plistlib
import shutil
import signal
import socket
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
    fail = os.environ.get("STUB_FAIL")
    if fail in ("request", "no account"):
        error = "no_account" if fail == "no account" else "failed"
        print(json.dumps({"ok": False, "error": error, "message": "raw words"}))
    else:
        print(json.dumps({"ok": True, "granted": fail != "access"}))
else:
    print(json.dumps({"ok": False, "error": "no_access"}))
"""

SWIFTC = """
import json, os, sys
from pathlib import Path
arguments = sys.argv[1:]
(Path(os.environ["HOME"]) / "swiftc-arguments").write_text(json.dumps(arguments))
target = Path(arguments[arguments.index("-o") + 1])
if os.environ.get("STUB_FAIL") == "shim":
    sys.exit("xcode-select: note: No developer tools were found")
if os.environ.get("STUB_FAIL") == "swiftc":
    target.write_text("half")
    sys.exit("error: the compiler says no")
target.write_text("#!" + sys.executable + "\\n" + HELPER)
target.chmod(0o755)
"""

# Starts and ends what the agent's file names, as launchd would, and notes each
# call. "silent" takes the agent and starts nothing.
LAUNCHCTL = """
import os, plistlib, signal, subprocess, sys, time
from pathlib import Path
home = Path(os.environ["HOME"])
loaded = home / "loaded"
with open(home / "launchctl-calls", "a") as log:
    log.write(" ".join(sys.argv[1:]) + "\\n")
verb, fail = sys.argv[1], os.environ.get("STUB_FAIL")
if verb == fail:
    sys.exit(f"{verb} failed: 5: Input/output error")
if verb == "print":
    sys.exit(0 if loaded.exists() else 113)
if verb == "bootstrap" and fail == "bootstrap once":
    tried = home / "tried"
    if not tried.exists():
        tried.write_text("")
        sys.exit("Bootstrap failed: 5: Input/output error")
if verb == "bootstrap":
    if loaded.exists():
        sys.exit("Bootstrap failed: 37: already loaded")
    pid = ""
    if fail != "silent":
        agent = plistlib.loads(Path(sys.argv[3]).read_bytes())
        with open(agent["StandardOutPath"], "a") as out:
            pid = str(subprocess.Popen(
                agent["ProgramArguments"],
                cwd=agent["WorkingDirectory"],
                env={"HOME": str(home), "PATH": "/usr/bin:/bin"},
                stdin=subprocess.DEVNULL, stdout=out, stderr=out,
                start_new_session=True,
            ).pid)
    loaded.write_text(pid)
if verb == "bootout":
    pid = loaded.read_text()
    loaded.unlink()
    try:
        os.kill(int(pid or "x"), signal.SIGTERM)
        for _ in range(100):
            os.kill(int(pid), 0)
            time.sleep(0.05)
    except (ValueError, ProcessLookupError):
        pass
"""


def free_port() -> int:
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return probe.getsockname()[1]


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
        self.log = self.home / "Library" / "Logs" / "Haushalt.log"
        self.port = free_port()

    def close(self) -> None:
        """End the server the stand-in for launchctl started, where one runs."""
        loaded = self.home / "loaded"
        if loaded.exists() and loaded.read_text():
            try:
                os.kill(int(loaded.read_text()), signal.SIGTERM)
            except ProcessLookupError:
                pass

    def stub(self, name: str, body: str) -> None:
        path = self.stubs / name
        path.write_text(f"#!{sys.executable}\n{body}")
        path.chmod(0o755)

    def run(self, *options: str, fail: str = "") -> subprocess.CompletedProcess:
        # no folder of the machine's own programs is searched
        for folder in self.environment["PATH"].split(os.pathsep):
            assert Path(folder).is_relative_to(self.home.parent)
        for name in ("launchctl", "swiftc"):
            found = shutil.which(name, path=self.environment["PATH"])
            assert found in (None, str(self.stubs / name))
        # a port of its own, and less patience than a person's Mac gets
        here = ["--port", str(self.port), "--wait", "5"]
        return subprocess.run(
            [sys.executable, str(SCRIPT), *here, *options],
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
    mac = Mac(tmp_path)
    yield mac
    mac.close()


def test_the_agent_names_the_interpreter_absolutely_and_is_kept_alive(mac):
    mac.install()

    agent = mac.plist()
    program = agent["ProgramArguments"]
    assert program[0] == str(mac.python)
    assert os.path.isabs(program[0])
    assert program[1:5] == ["-m", "haushalt", "--helper", str(mac.helper)]
    assert program[5:8] == ["--port", str(mac.port), "--instance"]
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
    info = str(ROOT / "helper" / "Info.plist")
    linker = ["-sectcreate", "__TEXT", "__info_plist", info]
    assert arguments[-8:] == [part for one in linker for part in ("-Xlinker", one)]
    assert mac.noted("helper-requests")[0] == "request_access"
    assert mac.helper.is_file()


def test_the_file_on_the_desktop_opens_the_page(mac):
    mac.install()

    link = plistlib.loads(mac.link.read_bytes())
    assert link == {"URL": f"http://127.0.0.1:{mac.port}/"}


def test_the_agent_starts_the_server_with_the_helper_as_it_is_written(mac):
    """As launchd would: its own arguments and folder, next to no environment."""
    drive = mac.home / "Library" / "Mobile Documents" / "com~apple~CloudDocs"
    drive.mkdir(parents=True)
    Household(mac.data, SystemClock()).add(SMOKE_DETECTOR)

    ran = mac.install()

    assert "Fertig" in ran.stdout
    for _ in range(100):
        if "ensure_list" in mac.noted("helper-requests"):
            break
        time.sleep(0.05)
    assert "ensure_list" in mac.noted("helper-requests")
    assert (drive / "Haushalt" / "data.json").read_bytes() == mac.data.read_bytes()


def test_a_port_another_program_holds_is_not_reported_as_a_start(mac, tmp_path):
    by_hand = subprocess.Popen(
        [sys.executable, "-m", "haushalt", "--data", str(tmp_path / "other.json")]
        + ["--port", str(mac.port)],
        cwd=ROOT,
        stdout=subprocess.PIPE,
        text=True,
    )
    try:
        assert by_hand.stdout is not None
        assert str(mac.port) in by_hand.stdout.readline()

        ran = mac.run("--wait", "1")
    finally:
        by_hand.terminate()
        by_hand.wait(timeout=10)
        assert by_hand.stdout is not None
        by_hand.stdout.close()

    assert ran.returncode == 1
    assert "Fertig" not in ran.stdout
    for said in (str(mac.port), "anderes Programm", "Ctrl+C", "noch einmal"):
        assert said in ran.stderr
    assert not mac.link.exists()


def test_a_server_that_never_answers_is_not_reported_as_a_start(mac):
    mac.log.parent.mkdir(parents=True)
    mac.log.write_text("what the server said last\n")

    ran = mac.run("--wait", "1", fail="silent")

    assert ran.returncode == 1
    assert "Fertig" not in ran.stdout
    for said in ("antwortet nicht", str(mac.log), "what the server said last"):
        assert said in ran.stderr
    assert not mac.link.exists()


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
        ("swiftc", ["Hilfsprogramm", "the compiler says no", "xcode-select --install"]),
        ("shim", ["No developer tools were found", "xcode-select --install"]),
        ("access", ["Datenschutz & Sicherheit → Erinnerungen", "noch einmal"]),
        ("request", ["raw words", "Datenschutz & Sicherheit", "noch einmal"]),
        ("no account", ["raw words", "bei iCloud an", "noch einmal"]),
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
    assert not mac.helper.with_name("reminders.new").exists()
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
    assert "ab und wieder an" in ran.stderr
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
    assert "schreiben darfst" in ran.stderr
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


@pytest.mark.parametrize("options", [[], ["--stop"], ["--uninstall"]])
def test_an_agent_that_cannot_be_looked_up_is_not_taken_as_absent(mac, options):
    mac.install()

    ran = mac.run(*options, fail="print")

    assert ran.returncode == 1
    assert "Input/output error" in ran.stderr
    assert "ab und wieder an" in ran.stderr
    assert mac.agent.exists()
    assert mac.helper.exists()


def test_stop_with_nothing_installed_promises_no_next_start(mac):
    ran = mac.run("--stop")

    assert ran.returncode == 0, ran.stderr
    assert "nicht installiert" in ran.stdout
    assert "Anmelden" not in ran.stdout
