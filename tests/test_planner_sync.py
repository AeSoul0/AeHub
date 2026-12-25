"""
@file tests/test_planner_sync.py
@description The month's expenses shared with the ÆPlan app (ADR-122): the
exchange with a device, the sums, and the tools Aurora changes them with.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest
from db_test_data import memory_database
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.api import planner as planner_api
from app.core import db as database
from app.core.security import Principal, resolve_principal
from app.domain.models.identity import RoleEnum
from app.domain.models.planner import PlannerBook, PlannerRecord
from app.planner import store
from app.skills import planner_skill
from app.skills.memory_skill import clear_memory_context, set_memory_context
from app.skills.registry import SkillRegistry

URL = "/api/v1/planner/sync"
NOW = datetime.now(timezone.utc)
FOOD = {"name": "Cibo", "color": "#7fe0c3"}
OTHER = {"name": "Altro", "color": "#8696ba"}


def ms(moment: datetime) -> int:
    return round(moment.timestamp() * 1000)


def change(record_id, kind, data, ago=60):
    return {"id": record_id, "kind": kind, "data": data, "changed_at": ms(NOW - timedelta(seconds=ago))}


def expense(amount, name="Pranzo", plan=None, day="2027-01-14", category="cibo"):
    return {"date": day, "name": name, "category": category, "amount": amount, "plan": plan}


BOOK = [
    change("cibo", "category", FOOD),
    change("altro", "category", OTHER),
    change("budget:2027-01", "budget", {"amount": 90000}),
    change(
        "p1", "plan", {"month": "2027-01", "name": "Pranzi", "category": "cibo", "amount": 8000, "limit": True}
    ),
    change(
        "p2", "plan", {"month": "2027-01", "name": "Telefono", "category": "altro", "amount": 1000, "limit": False}
    ),
]


@pytest.fixture
def world(monkeypatch):
    with memory_database(PlannerBook, PlannerRecord) as factory:
        monkeypatch.setattr(database, "SessionLocal", factory)
        app = FastAPI()
        app.include_router(planner_api.router)
        who = {"principal": Principal(id="me", role=RoleEnum.ADMIN, workspace_id="home")}
        app.dependency_overrides[resolve_principal] = lambda: who["principal"]

        def session():
            with factory() as db:
                yield db

        app.dependency_overrides[database.get_db] = session
        set_memory_context(session_id="run", workspace_id="home", principal_id="me")
        client = TestClient(app)
        client.who = who
        yield client
        clear_memory_context()


def sync(client, since=0, changes=()):
    reply = client.post(URL, json={"since": since, "changes": list(changes)})
    assert reply.status_code == 200, reply.text
    return reply.json()


def test_a_second_device_gets_what_the_first_sent(world):
    first = sync(world, 0, BOOK)
    assert first["changes"] == [] and first["count"] == 5 and not first["more"]
    second = sync(world)
    assert {row["id"] for row in second["changes"]} == {row["id"] for row in BOOK}
    assert second["changes"][0]["changed_at"] == BOOK[0]["changed_at"]
    assert sync(world, second["rev"])["changes"] == []


def test_the_later_change_stays_and_a_repeated_one_is_silent(world):
    rev = sync(world, 0, [*BOOK, change("e1", "expense", expense(650), ago=50)])["rev"]
    newer = sync(world, rev, [change("e1", "expense", expense(700), ago=10)])
    assert newer["rev"] == rev + 1
    late = sync(world, rev, [change("e1", "expense", expense(100), ago=30)])
    assert [row["data"]["amount"] for row in late["changes"]] == [700]
    again = sync(world, newer["rev"], [change("e1", "expense", expense(700), ago=10)])
    assert again["rev"] == newer["rev"] and again["changes"] == []


def test_a_deleted_record_reaches_the_other_device(world):
    rev = sync(world, 0, [*BOOK, change("e1", "expense", expense(650))])["rev"]
    gone = sync(world, rev, [change("e1", "expense", None, ago=5)])
    assert gone["count"] == 5
    assert [(row["id"], row["data"]) for row in sync(world, rev)["changes"]] == [("e1", None)]


def test_a_clock_ahead_does_not_win_forever(world):
    sync(world, 0, [*BOOK, change("e1", "expense", expense(650), ago=-86400)])
    planner_skill.planner_change("e1", amount=7)
    assert sync(world)["changes"][-1]["data"]["amount"] == 700


def test_a_restored_database_starts_over(world):
    sync(world, 0, BOOK)
    assert len(sync(world, 999)["changes"]) == 5


def test_a_long_history_comes_in_pages(world, monkeypatch):
    monkeypatch.setattr(store, "PAGE", 2)
    sync(world, 0, BOOK)
    seen, since, more = [], 0, True
    while more:
        page = sync(world, since)
        seen += [row["id"] for row in page["changes"]]
        since, more = page["rev"], page["more"]
    assert seen == [row["id"] for row in BOOK]


@pytest.mark.parametrize(
    "bad",
    [
        change("e1", "expense", expense(6.5)),
        change("e1", "expense", expense(650, day="2027-02-30")),
        change("e1", "expense", {**expense(650), "note": "x"}),
        change("b1", "budget", {"amount": 1}),
        change("budget:2027-13", "budget", {"amount": 1}),
        change("a/b", "expense", expense(650)),
        change("e1", "secret", {}),
    ],
)
def test_a_wrong_record_is_refused_and_nothing_is_kept(world, bad):
    assert world.post(URL, json={"since": 0, "changes": [*BOOK, bad]}).status_code == 422
    assert sync(world)["count"] == 0


def test_a_record_keeps_its_kind(world):
    sync(world, 0, BOOK)
    reply = world.post(URL, json={"since": 0, "changes": [change("p1", "expense", expense(650), ago=1)]})
    assert reply.status_code == 409


def test_only_the_owner_and_only_their_workspace(world):
    sync(world, 0, BOOK)
    world.who["principal"] = Principal(id="x", role=RoleEnum.MEMBER, workspace_id="home")
    assert world.post(URL, json={"since": 0, "changes": []}).status_code == 403
    world.who["principal"] = Principal(id="x", role=RoleEnum.ADMIN, workspace_id="other")
    assert sync(world)["changes"] == []


def test_aurora_records_an_expense_and_the_phone_gets_it(world):
    rev = sync(world, 0, BOOK)["rev"]
    said = planner_skill.planner_add_expense("Pranzo", 6.5, category="cibo", day="2027-01-14")
    assert "counted for 'Pranzi'" in said and "€810.00" in said
    (row,) = sync(world, rev)["changes"]
    assert row["data"] == expense(650, plan="p1")
    # The same name finds its category by itself, and only the excess lowers what is left.
    assert "€806.50" in planner_skill.planner_add_expense("pranzo", 77, day="2027-01-15")


def test_aurora_pays_a_planned_item_once(world):
    sync(world, 0, BOOK)
    assert "€10.00, 2027-01-01" in planner_skill.planner_pay_planned("telefono", month="2027-01")
    assert "already paid" in planner_skill.planner_pay_planned("telefono", month="2027-01")
    with pytest.raises(ValueError, match="Planned: Pranzi, Telefono"):
        planner_skill.planner_pay_planned("affitto", month="2027-01")
    month = planner_skill.planner_month("2027-01")
    assert "spent €10.00, still expected €80.00, left at the end €810.00" in month and "[id p2]" in month


def test_aurora_plans_changes_and_deletes(world):
    rev = sync(world, 0, BOOK)["rev"]
    planner_skill.planner_set_budget(1000, month="2027-02")
    assert "€1000.00" in planner_skill.planner_month("2027-03")
    planner_skill.planner_add_planned("Palestra", 30, month="2027-01")
    planner_skill.planner_add_expense("Pranzo", 5, category="cibo", day="2027-01-14")
    ids = {row["data"]["name"]: row["id"] for row in sync(world, rev)["changes"] if "name" in row["data"]}
    planner_skill.planner_change(ids["Pranzo"], category="Altro")
    assert planner_skill.planner_change(ids["Pranzo"], amount=5) == "Nothing to change."
    planner_skill.planner_delete("p1")
    rows = {row["id"]: row["data"] for row in sync(world)["changes"]}
    assert rows["p1"] is None
    assert rows[ids["Pranzo"]] == expense(500, category="altro")
    with pytest.raises(ValueError, match="No category 'casa'"):
        planner_skill.planner_add_expense("Lampada", 9, category="casa")
    with pytest.raises(ValueError, match="planner_month shows the ids"):
        planner_skill.planner_delete("cibo")


def test_the_tools_appear_with_the_first_exchange(world, monkeypatch):
    registry = SkillRegistry()
    registry.register_skill(planner_skill.get_skill())
    monkeypatch.setattr("app.skills.registry.skill_registry", registry)
    assert registry.get_tool_metadata("planner_month") is None
    sync(world, 0, BOOK)
    names = {tool.__name__ for tool in planner_skill.PlannerSkill().tools}
    assert names == set(planner_skill.PlannerSkill().get_tool_metadata()) == set(planner_skill.EXAMPLES)
    assert registry.get_tool("planner_delete") is not None
