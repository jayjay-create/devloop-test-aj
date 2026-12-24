"""The server as a program, with Reminders in a file instead of EventKit.

python tests/fake_server.py --data FILE --port PORT --helper REMINDERS_FILE
"""

import argparse
import json
import os
import sys
from itertools import count
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))

from haushalt import __main__, daemon
from haushalt.bridge import FakeBridge


class FileBridge(FakeBridge):
    """A FakeBridge that keeps its lists in a file a test can edit."""

    def __init__(self, path: Path) -> None:
        super().__init__()
        self.path = path

    def call(self, request: dict) -> dict:
        stored = json.loads(self.path.read_text()) if self.path.exists() else {}
        self.lists = stored.get("lists", {})
        self._ids = count(stored.get("next", 1))
        answer = super().call(request)
        number = next(self._ids)
        after = {"lists": self.lists, "next": number}
        # an idle run writes nothing, so it cannot undo what the test wrote
        if after != stored:
            write(self.path, after)
        return answer


def write(path: Path, content: dict) -> None:
    part = path.with_suffix(".part")
    part.write_text(json.dumps(content))
    os.replace(part, path)


if __name__ == "__main__":
    # left out, both would be the person's: the data file and the real helper
    required = argparse.ArgumentParser(allow_abbrev=False)
    required.add_argument("--data", required=True)
    required.add_argument("--helper", required=True)
    required.parse_known_args()
    # no run of this program may reach EventKit
    assert "EventKitBridge" in vars(__main__)
    vars(__main__)["EventKitBridge"] = FileBridge
    vars(daemon)["INTERVAL"] = 0.1
    __main__.main()
