from datetime import date

import pytest


class FixedClock:
    def __init__(self, today: date) -> None:
        self.day = today

    def today(self) -> date:
        return self.day


@pytest.fixture
def clock() -> FixedClock:
    return FixedClock(date(2026, 12, 24))


@pytest.fixture
def data_file(tmp_path):
    return tmp_path / "Haushalt" / "data.json"
