"""Start the server: python -m haushalt [--data FILE] [--port PORT] [--helper FILE]

Reminders are reached only where the built Swift helper is named with --helper.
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
PORT = 8737


def main() -> None:
    parser = argparse.ArgumentParser(prog="haushalt")
    parser.add_argument("--data", type=Path, default=DATA, help="data file")
    parser.add_argument("--port", type=int, default=PORT)
    parser.add_argument(
        "--helper", type=Path, help="built Swift helper, to remind in Reminders"
    )
    arguments = parser.parse_args()
    reminders = helper = None
    if arguments.helper is not None:
        # resolved: a bare name would be looked up in PATH
        helper = arguments.helper.resolve()
        reminders = OwnList(EventKitBridge(helper))
    household = Household(arguments.data, SystemClock(), reminders, helper)
    try:
        server = create_server(household, arguments.port)
    except OSError as error:
        sys.exit(
            f"Haushalt startet nicht auf Port {arguments.port}: {error.strerror}. "
            "Läuft es schon?"
        )
    with server:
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
