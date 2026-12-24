"""Start the server:
python -m haushalt [--data FILE] [--port PORT] [--helper FILE] [--icloud FOLDER]

Reminders are reached only where the built Swift helper is named with --helper.
The data file is copied to iCloud Drive; one named by --data is copied only where
--icloud names the folder, so that trying something leaves the drive alone.
"""

import argparse
import sys
import threading
from pathlib import Path

from haushalt import daemon
from haushalt.bridge_eventkit import EventKitBridge
from haushalt.household import Household, SystemClock
from haushalt.ownlist import OwnList
from haushalt.web import create_server

DATA = Path.home() / "Library" / "Application Support" / "Haushalt" / "data.json"
ICLOUD = Path.home() / "Library" / "Mobile Documents" / "com~apple~CloudDocs"
PORT = 8737


def main() -> None:
    parser = argparse.ArgumentParser(prog="haushalt")
    parser.add_argument("--data", type=Path, help="data file")
    parser.add_argument("--port", type=int, default=PORT)
    parser.add_argument(
        "--helper", type=Path, help="built Swift helper, to remind in Reminders"
    )
    parser.add_argument("--icloud", type=Path, help="iCloud Drive, for the copy")
    parser.add_argument("--instance", help="what /api/instance answers")
    arguments = parser.parse_args()
    data, icloud = arguments.data, arguments.icloud
    if data is None:
        data, icloud = DATA, icloud or ICLOUD
    reminders = helper = None
    if arguments.helper is not None:
        # resolved: a bare name would be looked up in PATH
        helper = arguments.helper.resolve()
        reminders = OwnList(EventKitBridge(helper))
    household = Household(data, SystemClock(), reminders, helper, icloud)
    try:
        server = create_server(household, arguments.port, arguments.instance)
    except OSError as error:
        sys.exit(
            f"Haushalt startet nicht auf Port {arguments.port}: {error.strerror}. "
            "Läuft es schon?"
        )
    with server:
        # what is there already, and what failed to be copied before
        household.copy()
        address = f"http://127.0.0.1:{server.server_address[1]}/"
        print(f"Haushalt läuft auf {address}", flush=True)
        if reminders is not None:
            threading.Thread(
                target=daemon.keep_running,
                args=(household, threading.Event()),
                daemon=True,
            ).start()
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass


if __name__ == "__main__":
    main()
