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
import http.client
import json
import os
import plistlib
import secrets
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
from haushalt.ownlist import BridgeError, OwnList
from haushalt.store import LIST_TITLE, copy_path, replace_file

LABEL = "de.haushalt-tool.server"
HELPER = DATA.parent / "reminders"
AGENT = Path.home() / "Library" / "LaunchAgents" / f"{LABEL}.plist"
LINK = Path.home() / "Desktop" / "Haushalt.webloc"
LOG = Path.home() / "Library" / "Logs" / "Haushalt.log"
COPY = copy_path(ICLOUD, DATA)

# what reading a file raises that is no property list, or one with no dictionary
UNREADABLE_AS_LINK = (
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
# how long the started server has to answer: launchd starts one that ended at
# once again only after ten seconds
WAIT = 30
# all this script starts itself; the helper it reaches through the bridge only
MAY_START = ("swiftc", "launchctl")
# what launchctl print answers for an agent that is not loaded
NOT_LOADED = 113

TOOLS = (
    "Installiere die Command Line Tools mit „xcode-select --install“ und starte "
    "die Installation noch einmal. Sind sie schon da, aktualisiere sie unter "
    "Systemeinstellungen → Allgemein → Softwareupdate."
)
LOG_IN_AGAIN = (
    "Melde dich am Mac ab und wieder an und führe den Befehl dann noch einmal aus."
)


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


def execute(command: list[str]) -> subprocess.CompletedProcess:
    """Start swiftc or launchctl. Nothing else is started from here."""
    if Path(command[0]).name not in MAY_START:
        raise RuntimeError(f"the install script may not start {command[0]}")
    return subprocess.run(
        command, capture_output=True, text=True, timeout=600, check=False
    )


def run(step: str, command: list[str], remedy: str) -> subprocess.CompletedProcess:
    """Execute; where it does not succeed, say which step and what to do."""
    try:
        done = execute(command)
    except (OSError, subprocess.TimeoutExpired) as error:
        raise Failed(f"{step} ist fehlgeschlagen: {error}\n{remedy}") from error
    if done.returncode != 0:
        said = (done.stderr or done.stdout).strip()
        raise Failed(f"{step} ist fehlgeschlagen:\n{said}\n{remedy}")
    return done


def build_helper(swiftc: str) -> None:
    HELPER.parent.mkdir(parents=True, exist_ok=True)
    built = HELPER.with_name(f"{HELPER.name}.new")
    sources = ROOT / "helper"
    command = [swiftc, "-o", str(built), str(sources / "reminders.swift")]
    # the text macOS shows when it asks for access travels inside the program
    for part in ("-sectcreate", "__TEXT", "__info_plist", str(sources / "Info.plist")):
        command += ["-Xlinker", part]
    try:
        run("Das Bauen des Hilfsprogramms", command, TOOLS)
        os.replace(built, HELPER)
    finally:
        # a build that failed leaves the helper there was
        built.unlink(missing_ok=True)


def request_access() -> None:
    try:
        granted = OwnList(EventKitBridge(HELPER)).request_access()
    except BridgeError as error:
        remedy = (
            "Melde dich in den Systemeinstellungen bei iCloud an, schalte dort die "
            "Erinnerungen ein und starte die Installation noch einmal."
            if error.code == "no_account"
            else "Starte die Installation noch einmal und beantworte die Nachfrage "
            "von macOS. Kommt keine, prüfe unter Systemeinstellungen → Datenschutz "
            "& Sicherheit → Erinnerungen, ob der Zugriff erlaubt ist."
        )
        raise Failed(
            "Die Anfrage nach dem Zugriff auf Erinnerungen ist fehlgeschlagen: "
            f"{error.message or error.code}\n{remedy}"
        ) from error
    if not granted:
        raise Failed(
            "Kein Zugriff auf Erinnerungen. Erlaube ihn unter Systemeinstellungen → "
            "Datenschutz & Sicherheit → Erinnerungen und starte die Installation "
            "noch einmal."
        )


def address(port: int) -> str:
    return f"http://127.0.0.1:{port}/"


def agent(python: str, port: int, instance: str) -> dict:
    program = [python, "-m", "haushalt", "--helper", str(HELPER)]
    return {
        "Label": LABEL,
        "ProgramArguments": [*program, "--port", str(port), "--instance", instance],
        "WorkingDirectory": str(ROOT),
        "RunAtLoad": True,
        "KeepAlive": True,
        "StandardOutPath": str(LOG),
        "StandardErrorPath": str(LOG),
    }


def link_is_ours(port: int) -> bool | None:
    """Whether the file on the Desktop is the tool's; None where there is none."""
    try:
        held = LINK.read_bytes()
    except FileNotFoundError:
        return None
    try:
        return plistlib.loads(held).get("URL") == address(port)
    except UNREADABLE_AS_LINK:  # whatever else it is, it is not ours
        return False


def domain() -> str:
    return f"gui/{os.getuid()}"


def unload(launchctl: str) -> bool:
    """End the running agent; whether there was one."""
    service = f"{domain()}/{LABEL}"
    step = "Das Nachsehen, ob Haushalt läuft,"
    try:
        looked = execute([launchctl, "print", service])
    except (OSError, subprocess.TimeoutExpired) as error:
        raise Failed(f"{step} ist fehlgeschlagen: {error}\n{LOG_IN_AGAIN}") from error
    if looked.returncode == NOT_LOADED:
        return False
    if looked.returncode != 0:
        said = (looked.stderr or looked.stdout).strip()
        raise Failed(f"{step} ist fehlgeschlagen:\n{said}\n{LOG_IN_AGAIN}")
    run("Das Anhalten von Haushalt", [launchctl, "bootout", service], LOG_IN_AGAIN)
    return True


def start(launchctl: str) -> None:
    for attempt in range(1, ATTEMPTS + 1):
        try:
            run(
                "Das Starten von Haushalt",
                [launchctl, "bootstrap", domain(), str(AGENT)],
                LOG_IN_AGAIN,
            )
        except Failed:
            if attempt == ATTEMPTS:
                raise
            time.sleep(1)
        else:
            return


def answering(port: int) -> str | None:
    """The instance the server on `port` names, "" for any other program that
    takes the connection, None where none does."""
    connection = http.client.HTTPConnection("127.0.0.1", port, timeout=1)
    try:
        connection.connect()
    except OSError:
        return None
    try:
        connection.request("GET", "/api/instance")
        return str(json.loads(connection.getresponse().read())["instance"])
    except (
        OSError,
        http.client.HTTPException,
        ValueError,
        KeyError,
        TypeError,
        RecursionError,
    ):
        return ""
    finally:
        connection.close()


def last_lines(path: Path) -> str:
    try:
        lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError as error:
        return str(error)
    return "\n".join(lines[-5:])


def confirm(port: int, instance: str, wait: float) -> None:
    """Return once the server that was just started is the one that answers."""
    deadline = time.monotonic() + wait
    while (answer := answering(port)) != instance:
        if time.monotonic() < deadline:
            time.sleep(0.2)
        elif answer is None:
            raise Failed(
                "Haushalt antwortet nicht. Starte die Installation noch einmal; "
                f"bleibt es dabei, steht die Ursache in {LOG}. Zuletzt stand dort:\n"
                f"{last_lines(LOG)}"
            )
        else:
            raise Failed(
                f"Haushalt ist nicht gestartet: Auf Port {port} antwortet schon ein "
                "anderes Programm, vielleicht ein von Hand gestartetes Haushalt. "
                "Beende es (mit Ctrl+C in dem Terminal-Fenster, in dem es läuft) und "
                "starte die Installation noch einmal."
            )


def install(port: int, wait: float) -> None:
    # all that can be missing is looked for before anything is changed
    python = find_python()
    swiftc = find_program("swiftc", TOOLS)
    launchctl = find_launchctl()
    if link_is_ours(port) is False:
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
    instance = secrets.token_hex(8)
    replace_file(AGENT, plistlib.dumps(agent(python, port, instance)))
    unload(launchctl)
    start(launchctl)
    confirm(port, instance, wait)
    LINK.parent.mkdir(parents=True, exist_ok=True)
    replace_file(LINK, plistlib.dumps({"URL": address(port)}))
    print(
        f"Fertig. Ein Doppelklick auf {LINK.name} auf dem Schreibtisch öffnet "
        f"{address(port)}\n"
        f"Deine Daten: {DATA}\n"
        f"Die Kopie: {COPY}\n"
        f"Meldungen des Programms: {LOG}"
    )


def stop_server() -> None:
    loaded = unload(find_launchctl())
    if AGENT.exists():
        print(
            "Haushalt ist angehalten. Beim nächsten Anmelden startet es wieder; "
            "sofort wieder startet es, wenn du die Installation noch einmal ausführst."
        )
    elif loaded:
        print("Haushalt ist angehalten. Es ist nicht installiert.")
    else:
        print("Haushalt ist nicht installiert; es gibt nichts anzuhalten.")


def uninstall(port: int) -> None:
    unload(find_launchctl())
    AGENT.unlink(missing_ok=True)
    HELPER.unlink(missing_ok=True)
    if link_is_ours(port):
        LINK.unlink()
    print(
        "Haushalt ist entfernt. Es bleiben:\n"
        f"Deine Daten: {DATA}\n"
        f"Die Kopie: {COPY}\n"
        f"Meldungen des Programms: {LOG}\n"
        f"Das Programm: {ROOT}\n"
        f"Die Liste „{LIST_TITLE}“ in Erinnerungen samt ihren Erinnerungen"
    )


def main() -> None:
    parser = argparse.ArgumentParser(prog="install.py", allow_abbrev=False)
    action = parser.add_mutually_exclusive_group()
    action.add_argument("--stop", action="store_true", help="den Server anhalten")
    action.add_argument(
        "--uninstall", action="store_true", help="entfernen; die Daten bleiben"
    )
    # for the tests, which must not meet the port of an installed Haushalt
    parser.add_argument("--port", type=int, default=PORT, help=argparse.SUPPRESS)
    parser.add_argument("--wait", type=float, default=WAIT, help=argparse.SUPPRESS)
    arguments = parser.parse_args()
    try:
        if arguments.stop:
            stop_server()
        elif arguments.uninstall:
            uninstall(arguments.port)
        else:
            install(arguments.port, arguments.wait)
    except Failed as failed:
        sys.exit(f"Abgebrochen. {failed}")
    except OSError as error:
        sys.exit(
            f"Abgebrochen, weil das nicht ging: {error}\n"
            "Prüfe, ob du in diese Datei und ihren Ordner schreiben darfst und ob "
            "genug Speicherplatz frei ist, und führe den Befehl noch einmal aus."
        )


if __name__ == "__main__":
    main()
