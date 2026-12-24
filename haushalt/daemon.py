"""The loop that keeps Reminders up to date."""

import threading

from haushalt.household import Household

INTERVAL = 300  # seconds


def keep_running(household: Household, stop: threading.Event) -> None:
    """Run now, after every write of the page, and every INTERVAL seconds."""
    while not stop.is_set():
        # before the run: a write made during it wants another one
        household.wake.clear()
        household.run()
        household.wake.wait(INTERVAL)
