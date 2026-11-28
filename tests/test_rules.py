"""One parametrised table of every refusal, run with the clock overridden
under each INSPECTION_REQUIRED_FOR setting.
Only rows tagged 'inspection' move when the setting changes.
"""

import csv
import json
import re
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from roomready.app import create_app
from roomready.clock import get_clock
from tests.conftest import T0, iso, make_settings


ROWS = list(
    csv.DictReader(
        (Path(__file__).parent / "rules.csv").open(encoding="utf-8")
    )
)

SETTINGS = {
    "all": "Standard,Deluxe,Suite",
    "deluxe_suite": "Deluxe,Suite",
    "standard_deluxe": "Standard,Deluxe",
}


def step(client, text, last):
    """Execute one workflow step from a CSV instruction."""
    parts = text.split()
    verb = parts[0]
    args = parts[1:]

    if verb == "checkout":
        room = args[0]
        last["room"] = room

        return client.post(
            "/checkouts",
            json={
                "room": room,
                "at": iso(T0),
            },
        )

    if verb == "checkout_without_time":
        room = args[0]
        last["room"] = room

        return client.post(
            "/checkouts",
            json={"room": room},
        )

    if verb == "assign":
        room = args[0]
        housekeeper = args[1]

        response = client.post(
            "/assignments",
            json={
                "room": room,
                "housekeeper": housekeeper,
            },
        )

        if response.status_code == 201:
            last["assignment"] = response.json()["assignment_id"]
            last["room"] = room

        return response

    if verb in ("start", "finish"):
        assignment_id = last.get("assignment")

        if assignment_id is None:
            raise AssertionError(
                f"Cannot {verb}: no successful assignment has been created"
            )

        return client.post(
            f"/assignments/{assignment_id}/{verb}"
        )

    if verb == "inspect":
        room = last["room"]
        inspector = args[0]
        result = args[1]

        return client.post(
            "/inspections",
            json={
                "room": room,
                "inspector": inspector,
                "result": result,
            },
        )

    raise ValueError(f"Unknown workflow instruction: {text}")


def run_case(client, row):
    """Run setup instructions, then execute the requested action."""
    last = {}

    for instruction in filter(None, row["setup"].split(";")):
        response = step(client, instruction.strip(), last)

        assert response.status_code in (200, 201), (
            f"Setup failed for case {row['case']}: "
            f"{instruction}; "
            f"received {response.status_code}: {response.text}"
        )

    return step(client, row["action"].strip(), last)


@pytest.mark.parametrize("mode", list(SETTINGS))
@pytest.mark.parametrize(
    "row",
    ROWS,
    ids=[row["case"] for row in ROWS],
)
def test_rule_table(tmp_path, clock, row, mode):
    app = create_app(
        make_settings(
            tmp_path,
            inspection_required_for=SETTINGS[mode],
        )
    )

    app.dependency_overrides[get_clock] = lambda: clock

    with TestClient(app) as client:
        response = run_case(client, row)

    expected_status = int(row[f"status_{mode}"])

    assert response.status_code == expected_status, (
        f"Case: {row['case']}; "
        f"Mode: {mode}; "
        f"Expected: {expected_status}; "
        f"Received: {response.status_code}; "
        f"Response: {response.text}"
    )

    expected_type = row[f"type_{mode}"]

    if expected_type:
        assert response.json()["type"] == expected_type

    if row["tag"] == "inspection" and expected_type:
        assert response.json()["state"] == "ready"
        assert response.json()["needs"] == "checkin"


def test_only_inspection_rows_move_when_the_setting_changes():
    def outcome(row, mode):
        return (
            row[f"status_{mode}"],
            row[f"type_{mode}"],
        )

    moved = {
        row["case"]
        for row in ROWS
        if len({outcome(row, mode) for mode in SETTINGS}) > 1
    }

    expected_moved = {
        row["case"]
        for row in ROWS
        if row["tag"] == "inspection"
    }

    assert moved == expected_moved
    assert len(moved) == 2

    moved_by_deluxe_suite = {
        row["case"]
        for row in ROWS
        if outcome(row, "all") != outcome(row, "deluxe_suite")
    }

    assert moved_by_deluxe_suite == {
        "finish_standard_no_inspection"
    }, "A Suite still waits for inspection"

    moved_by_standard_deluxe = {
        row["case"]
        for row in ROWS
        if outcome(row, "all") != outcome(row, "standard_deluxe")
    }

    assert moved_by_standard_deluxe == {
        "finish_suite_no_inspection"
    }


def test_every_refusal_type_has_a_row():
    types = {
        row[f"type_{mode}"]
        for row in ROWS
        for mode in SETTINGS
    }

    assert types >= {
        "/errors/room-not-occupied",
        "/errors/validation",
        "/errors/step-skipped",
        "/errors/already-assigned",
        "/errors/self-inspection",
    }

    expected_cases = {
        "checkout_ok",
        "not_occupied",
        "malformed",
        "assign_dirty",
        "assign_occupied",
        "assign_twice",
        "start_before_assign",
        "finish_before_start",
        "inspect_before_finish",
        "self_inspect",
        "pass",
        "fail",
        "finish_standard_no_inspection",
        "finish_suite_no_inspection",
    }

    assert {row["case"] for row in ROWS} == expected_cases


def test_a_standard_finish_goes_straight_to_ready_with_the_margin_when_no_inspection_is_required(
    tmp_path,
    clock,
):
    app = create_app(
        make_settings(
            tmp_path,
            inspection_required_for="Deluxe,Suite",
        )
    )

    app.dependency_overrides[get_clock] = lambda: clock

    with TestClient(app) as client:
        checkout = client.post(
            "/checkouts",
            json={
                "room": "101",
                "at": iso(T0),
                "arrival_at": "2026-09-28T13:00:00Z",
            },
        )
        assert checkout.status_code == 201, checkout.text

        assignment_response = client.post(
            "/assignments",
            json={
                "room": "101",
                "housekeeper": "HK03",
            },
        )
        assert assignment_response.status_code == 201, assignment_response.text

        assignment = assignment_response.json()

        start = client.post(
            f"/assignments/{assignment['assignment_id']}/start"
        )
        assert start.status_code == 200, start.text

        clean = clock.advance(minutes=30)

        response = client.post(
            f"/assignments/{assignment['assignment_id']}/finish"
        )

        assert response.status_code == 200, response.text
        assert response.json()["clean_minutes"] == 30

        room_response = client.get(
            "/properties/harbour-view/rooms/101"
        )
        assert room_response.json()["state"] == "ready"

        history_response = client.get(
            "/properties/harbour-view/rooms/101/history"
        )

        events = history_response.json()["events"]

        assert events[-2:] == [
            {
                "at": "2026-09-28T11:10:00Z",
                "kind": "finished",
                "clean_minutes": 30,
            },
            {
                "at": "2026-09-28T11:10:00Z",
                "kind": "ready",
                "margin_minutes": 110,
                "arrival_at": "2026-09-28T13:00:00Z",
            },
        ]

        assert iso(clean) == "2026-09-28T11:10:00Z"

        inspection_response = client.post(
            "/inspections",
            json={
                "room": "101",
                "inspector": "HK01",
                "result": "pass",
            },
        )

        assert inspection_response.status_code == 409
        assert (
            inspection_response.json()["type"]
            == "/errors/step-skipped"
        )

        checkout = client.post(
            "/checkouts",
            json={
                "room": "214",
                "at": iso(T0),
            },
        )
        assert checkout.status_code == 201, checkout.text

        assignment_response = client.post(
            "/assignments",
            json={
                "room": "214",
                "housekeeper": "HK03",
            },
        )
        assert assignment_response.status_code == 201, assignment_response.text

        assignment = assignment_response.json()

        start = client.post(
            f"/assignments/{assignment['assignment_id']}/start"
        )
        assert start.status_code == 200, start.text

        finish = client.post(
            f"/assignments/{assignment['assignment_id']}/finish"
        )
        assert finish.status_code == 200, finish.text

        room_response = client.get(
            "/properties/harbour-view/rooms/214"
        )

        assert room_response.json()["state"] == "toinspect"


def test_settings_endpoint_shows_the_live_values(tmp_path, clock):
    app = create_app(
        make_settings(
            tmp_path,
            inspection_required_for="Deluxe,Suite",
            stall_after_minutes=45,
        )
    )

    with TestClient(app) as client:
        response = client.get("/settings")

    assert response.json() == {
        "inspection_required_for": ["Deluxe", "Suite"],
        "stall_after_minutes": 45,
    }


def test_an_unknown_room_type_in_the_setting_is_refused_at_start(tmp_path):
    with pytest.raises(ValueError, match="Villa"):
        make_settings(
            tmp_path,
            inspection_required_for="Standard,Villa",
        )


def test_the_rule_book_shows_the_rows_the_tests_run():
    """The Rule book rows in app.js match tests/rules.csv."""
    js_path = (
        Path(__file__).resolve().parent.parent
        / "roomready"
        / "static"
        / "app.js"
    )

    js = js_path.read_text(encoding="utf-8")

    match = re.search(
        r"var RULES = (\[.*?\]);\n",
        js,
        re.DOTALL,
    )

    assert match is not None, "RULES table was not found in app.js"

    shown = json.loads(match.group(1))

    assert [
        (row["case"], row["tag"])
        for row in shown
    ] == [
        (row["case"], row["tag"])
        for row in ROWS
    ]

    for js_row, csv_row in zip(shown, ROWS):
        for mode in SETTINGS:
            assert js_row[mode] == [
                csv_row[f"status_{mode}"],
                csv_row[f"type_{mode}"],
            ], (csv_row["case"], mode)
