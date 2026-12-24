def items_of(wall: dict) -> list:
    rows = [item for month in wall["months"] for item in month["items"]]
    return rows + wall["beyond"]


SMOKE_DETECTOR = {
    "kind": "maintenance",
    "title": "Rauchmelder prüfen",
    "note": "Flur und Schlafzimmer",
    "first_due": "2027-01-12",
    "every": [6, "months"],
    "mode": "after_completion",
}

CAR_INSPECTION = {
    "kind": "inspection",
    "title": "TÜV",
    "note": "",
    "first_due": "2027-03-31",
    "every": [2, "years"],
    "mode": "fixed",
}

ELECTRICITY = {
    "kind": "cancellation",
    "title": "Strom",
    "note": "Kundennr. im Ordner",
    "contract_end": "2027-12-31",
    "notice": [3, "months"],
    "renewal": [12, "months"],
}
