from datetime import date, datetime, time

import pytest


class FixedClock:
    def __init__(self, today: date) -> None:
        self.day = today
        self.time = time(8, 0)

    def today(self) -> date:
        return self.day

    def now(self) -> datetime:
        return datetime.combine(self.day, self.time)


@pytest.fixture(autouse=True)
def own_home(tmp_path_factory, monkeypatch):
    """No test, and no program one starts, sees the person's data or drive."""
    monkeypatch.setenv("HOME", str(tmp_path_factory.mktemp("home")))


@pytest.fixture
def clock() -> FixedClock:
    return FixedClock(date(2026, 12, 24))


@pytest.fixture
def data_file(tmp_path):
    return tmp_path / "Haushalt" / "data.json"
