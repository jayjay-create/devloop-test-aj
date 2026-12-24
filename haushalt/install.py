"""Install, stop and remove the tool on this Mac:

python3.14 haushalt/install.py [--stop | --uninstall]

Without an option it builds the Swift helper, asks for access to Reminders,
writes the launchd agent that keeps the server running and puts a link to the
page on the Desktop. Running it again replaces all of that; no data is touched.
"""

import sys

# said in plain words by an older Python too, so nothing newer stands above it
if sys.version_info < (3, 14):  # noqa: UP036
    sys.exit(
        "Haushalt braucht Python 3.14 von Homebrew. Installiere es mit "
        "„brew install python@3.14“ und starte dieses Skript damit."
    )

import argparse
import os
import plistlib
import shutil
import subprocess
import time
from pathlib import Path
from xml.parsers.expat import ExpatError

ROOT = Path(__file__).resolve().parent.parent
if not __package__:  # started by its path, from anywhere
    sys.path.insert(0, str(ROOT))

from haushalt.__main__ import DATA, ICLOUD, PORT
from haushalt.bridge_eventkit import EventKitBridge
from haushalt.store import replace_file

LABEL = "de.haushalt-tool.server"
HELPER = DATA.parent / "reminders"
AGENT = Path.home() / "Library" / "LaunchAgents" / f"{LABEL}.plist"
LINK = Path.home() / "Desktop" / "Haushalt.webloc"
LOG = Path.home() / "Library" / "Logs" / "Haushalt.log"
ADDRESS = f"http://127.0.0.1:{PORT}/"

# what reading a file raises that is no property list, or one with no dictionary
NO_LINK = (
    ValueError,
    TypeError,
    KeyError,
    IndexError,
    AttributeError,
    OverflowError,
    RecursionError,
    ExpatError,
)

# launchd needs a moment after an agent was ended before it takes it again
ATTEMPTS = 5


class Failed(Exception):
    """A step failed; the message says which and what the person does."""


def find_python() -> str:
    """Homebrew's Python 3.14, by a path that outlives an upgrade."""
    for prefix in (os.environ.get("HOMEBREW_PREFIX"), "/opt/homebrew", "/usr/local"):
        if prefix:
            path = Path(prefix) / "opt" / "python@3.14" / "bin" / "python3.14"
            if path.exists():
                return os.path.abspath(path)  # not resolved: that names a version
    raise Failed(
        "Python 3.14 von Homebrew fehlt. Installiere es mit "
        "„brew install python@3.14“ und starte die Installation noch einmal."
    )


def find_program(name: str, remedy: str) -> str:
    found = shutil.which(name)
    if found is None:
        raise Failed(f"Das Programm {name} fehlt. {remedy}")
    return found


def find_launchctl() -> str:
    return find_program(
        "launchctl", "Es gehört zu macOS; Haushalt läuft nur auf dem Mac."
    )


def run(step: str, command: list[str]) -> None:
    try:
        done = subprocess.run(
            command, capture_output=True, text=True, timeout=600, check=False
        )
    except (OSError, subprocess.TimeoutExpired) as error:
        raise Failed(f"{step} ist fehlgeschlagen: {error}") from error
    if done.returncode != 0:
        said = (done.stderr or done.stdout).strip()
        raise Failed(f"{step} ist fehlgeschlagen:\n{said}")


def build_helper(swiftc: str) -> None:
    HELPER.parent.mkdir(parents=True, exist_ok=True)
    built = HELPER.with_name(f"{HELPER.name}.new")
    sources = ROOT / "helper"
    command = [swiftc, "-o", str(built), str(sources / "reminders.swift")]
    # the text macOS shows when it asks for access travels inside the program
    for part in ("-sectcreate", "__TEXT", "__info_plist", str(sources / "Info.plist")):
        command += ["-Xlinker", part]
    try:
        run("Das Bauen des Hilfsprogramms", command)
        os.replace(built, HELPER)
    finally:
        # a build that failed leaves the helper there was
        built.unlink(missing_ok=True)


def request_access() -> None:
    answer = EventKitBridge(HELPER).call({"op": "request_access"})
    if not answer["ok"]:
        said = answer.get("message") or answer.get("error")
        raise Failed(
            f"Die Anfrage nach dem Zugriff auf Erinnerungen ist fehlgeschlagen: {said}"
        )
    if not answer.get("granted"):
        raise Failed(
            "Kein Zugriff auf Erinnerungen. Erlaube ihn unter Systemeinstellungen → "
            "Datenschutz & Sicherheit → Erinnerungen und starte die Installation "
            "noch einmal."
        )


def agent(python: str) -> dict:
    return {
        "Label": LABEL,
        "ProgramArguments": [python, "-m", "haushalt", "--helper", str(HELPER)],
        "WorkingDirectory": str(ROOT),
        "RunAtLoad": True,
        "KeepAlive": True,
        "StandardOutPath": str(LOG),
        "StandardErrorPath": str(LOG),
    }


def link_is_ours() -> bool | None:
    """Whether the file on the Desktop is the tool's; None where there is none."""
    try:
        held = LINK.read_bytes()
    except FileNotFoundError:
        return None
    try:
        return plistlib.loads(held).get("URL") == ADDRESS
    except NO_LINK:  # whatever else it is, it is not ours
        return False


def domain() -> str:
    return f"gui/{os.getuid()}"


def stop(launchctl: str) -> None:
    """End the running agent, where there is one."""
    service = f"{domain()}/{LABEL}"
    looked = subprocess.run(
        [launchctl, "print", service], capture_output=True, check=False
    )
    if looked.returncode == 0:
        run("Das Anhalten von Haushalt", [launchctl, "bootout", service])


def start(launchctl: str) -> None:
    for attempt in range(1, ATTEMPTS + 1):
        try:
            run(
                "Das Starten von Haushalt",
                [launchctl, "bootstrap", domain(), str(AGENT)],
            )
        except Failed:
            if attempt == ATTEMPTS:
                raise
            time.sleep(1)
        else:
            return


def install() -> None:
    # all that can be missing is looked for before anything is changed
    python = find_python()
    swiftc = find_program(
        "swiftc", "Installiere die Command Line Tools mit „xcode-select --install“."
    )
    launchctl = find_launchctl()
    if link_is_ours() is False:
        raise Failed(
            f"Auf dem Schreibtisch liegt schon eine andere Datei {LINK.name}. "
            "Benenne sie um und starte die Installation noch einmal."
        )
    print("Baue das Hilfsprogramm für Erinnerungen …", flush=True)
    build_helper(swiftc)
    print(
        "Frage nach dem Zugriff auf Erinnerungen. Wenn macOS fragt, erlaube ihn …",
        flush=True,
    )
    request_access()
    print("Richte den Start beim Anmelden ein …", flush=True)
    AGENT.parent.mkdir(parents=True, exist_ok=True)
    LOG.parent.mkdir(parents=True, exist_ok=True)
    replace_file(AGENT, plistlib.dumps(agent(python)))
    stop(launchctl)
    start(launchctl)
    LINK.parent.mkdir(parents=True, exist_ok=True)
    replace_file(LINK, plistlib.dumps({"URL": ADDRESS}))
    print(
        f"Fertig. Ein Doppelklick auf {LINK.name} auf dem Schreibtisch öffnet "
        f"{ADDRESS}\n"
        f"Deine Daten: {DATA}\n"
        f"Die Kopie: {ICLOUD / 'Haushalt' / DATA.name}\n"
        f"Meldungen des Programms: {LOG}"
    )


def end() -> None:
    stop(find_launchctl())
    print(
        "Haushalt ist angehalten. Beim nächsten Anmelden startet es wieder; sofort "
        "wieder startet es, wenn du die Installation noch einmal ausführst."
    )


def uninstall() -> None:
    stop(find_launchctl())
    AGENT.unlink(missing_ok=True)
    HELPER.unlink(missing_ok=True)
    if link_is_ours():
        LINK.unlink()
    print(
        "Haushalt ist entfernt. Es bleiben:\n"
        f"Deine Daten: {DATA}\n"
        f"Die Kopie: {ICLOUD / 'Haushalt' / DATA.name}\n"
        f"Meldungen des Programms: {LOG}\n"
        f"Das Programm: {ROOT}\n"
        "Die Liste „Haushalt (Tool)“ in Erinnerungen samt ihren Erinnerungen"
    )


def main() -> None:
    parser = argparse.ArgumentParser(prog="install.py", allow_abbrev=False)
    action = parser.add_mutually_exclusive_group()
    action.add_argument("--stop", action="store_true", help="den Server anhalten")
    action.add_argument(
        "--uninstall", action="store_true", help="entfernen; die Daten bleiben"
    )
    arguments = parser.parse_args()
    try:
        if arguments.stop:
            end()
        elif arguments.uninstall:
            uninstall()
        else:
            install()
    except Failed as failed:
        sys.exit(f"Abgebrochen. {failed}")
    except OSError as error:
        sys.exit(f"Abgebrochen, weil das nicht ging: {error}")


if __name__ == "__main__":
    main()
