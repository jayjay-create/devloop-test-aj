"""Start the server: python -m haushalt [--data FILE] [--port PORT]"""

import argparse
from datetime import date
from pathlib import Path

from haushalt.household import Household
from haushalt.web import create_server

DATA = Path.home() / "Library" / "Application Support" / "Haushalt" / "data.json"
PORT = 8737


class SystemClock:
    def today(self) -> date:
        return date.today()


def main() -> None:
    parser = argparse.ArgumentParser(prog="haushalt")
    parser.add_argument("--data", type=Path, default=DATA, help="data file")
    parser.add_argument("--port", type=int, default=PORT)
    arguments = parser.parse_args()
    server = create_server(Household(arguments.data, SystemClock()), arguments.port)
    with server:
        address = f"http://127.0.0.1:{server.server_address[1]}/"
        print(f"Haushalt läuft auf {address}", flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass


if __name__ == "__main__":
    main()
