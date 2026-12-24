"""Start the server: python -m haushalt [--data FILE] [--port PORT]"""

import argparse
import sys
from datetime import date
from pathlib import Path

from haushalt.household import Household
from haushalt.web import create_server

DATA = Path.home() / "Library" / "Application Support" / "Haushalt" / "data.json"
PORT = 8737


def main() -> None:
    parser = argparse.ArgumentParser(prog="haushalt")
    parser.add_argument("--data", type=Path, default=DATA, help="data file")
    parser.add_argument("--port", type=int, default=PORT)
    arguments = parser.parse_args()
    try:
        server = create_server(Household(arguments.data, date), arguments.port)
    except OSError as error:
        sys.exit(
            f"Haushalt startet nicht auf Port {arguments.port}: {error.strerror}. "
            "Läuft es schon?"
        )
    with server:
        address = f"http://127.0.0.1:{server.server_address[1]}/"
        print(f"Haushalt läuft auf {address}", flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass


if __name__ == "__main__":
    main()
