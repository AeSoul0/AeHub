"""
@file backend/app/skills/planner_skill.py
@description The owner's monthly expenses, kept with the ÆPlan app (ADR-122).

    planner_month         LOW     a month: budget, spent, left, items, ids
    planner_add_expense   LOW     something spent
    planner_add_planned   LOW     something expected in a month
    planner_pay_planned   LOW     a planned item is paid
    planner_set_budget    LOW     a month's budget
    planner_change        MEDIUM  name, amount, category or day of a record
    planner_delete        HIGH    delete an expense or a planned item

The tools exist only once a device has sent its expenses. The phone gets
what they change at its next exchange.
"""

from __future__ import annotations

import logging
import secrets
from datetime import date, datetime
from typing import Any, Callable, Dict, List, Optional, Tuple

from sqlalchemy.orm import Session as DBSession

from app.core.principal import Permission
from app.planner.ledger import OTHER, Item, Ledger, euros
from app.planner.records import BUDGET_PREFIX, checked
from app.planner.store import in_use, live_records, write
from app.skills.memory_skill import current_memory_scope

from .base import BaseSkill, BuiltinSkill, RiskLevel, SkillMetadata, ToolFactory, ToolMetadata, tool_map

logger = logging.getLogger(__name__)

_NAME = {"type": "string", "minLength": 1, "maxLength": 80}
_AMOUNT = {"type": "number", "exclusiveMinimum": 0, "maximum": 99_999_999, "description": "Euros, for example 6.5"}
_CATEGORY = {"type": "string", "maxLength": 80, "description": "A category's name; leave out to let ÆHub pick it"}
_MONTH = {"type": "string", "pattern": "^[0-9]{4}-(0[1-9]|1[0-2])$", "description": "YYYY-MM; this month if left out"}
_DAY = {"type": "string", "pattern": "^[0-9]{4}-[0-9]{2}-[0-9]{2}$", "description": "YYYY-MM-DD; today if left out"}
_ID = {"type": "string", "minLength": 1, "maxLength": 64, "description": "The id planner_month shows"}

# Words that pick these tools in the skill index (M15), Italian and English.
EXAMPLES = {
    "planner_month": [
        "quanto mi resta",
        "quanto ho speso",
        "spese del mese",
        "budget",
        "rimanenza",
        "how much is left",
        "my expenses",
        "spending this month",
    ],
    "planner_add_expense": [
        "ho speso",
        "segna la spesa",
        "aggiungi una spesa",
        "ho pagato",
        "I spent",
        "add an expense",
    ],
    "planner_add_planned": ["spesa prevista", "aggiungi alle previste", "limite di spesa", "planned expense"],
    "planner_pay_planned": ["ho pagato la rata", "segna pagata", "ho pagato il telefono", "mark as paid", "I paid"],
    "planner_set_budget": ["imposta il budget", "cambia budget", "set my budget"],
    "planner_change": [
        "correggi la spesa",
        "cambia importo",
        "sposta la spesa",
        "fix the expense",
        "change the amount",
    ],
    "planner_delete": ["elimina la spesa", "togli la spesa", "delete the expense"],
}


def _today() -> date:
    return datetime.now().astimezone().date()


def _cents(amount: float) -> int:
    return round(amount * 100)


def _new_id(prefix: str) -> str:
    return prefix + secrets.token_hex(8)


def _open(db: DBSession) -> Tuple[str, Ledger]:
    workspace = current_memory_scope().workspace_id
    return workspace, Ledger(live_records(db, workspace))


def _category(ledger: Ledger, wanted: str) -> str:
    found = ledger.find_category(wanted)
    if found is None:
        names = ", ".join(str(item.data["name"]) for item in ledger.of("category"))
        raise ValueError(f"No category '{wanted}'. The categories are: {names}.")
    return found


def _record(ledger: Ledger, record_id: str) -> Item:
    item = ledger.items.get(record_id)
    if item is None or item.kind not in ("expense", "plan"):
        raise ValueError(f"No expense or planned item with id '{record_id}': planner_month shows the ids.")
    return item


def _left(db: DBSession, workspace: str, month: str) -> str:
    view = Ledger(live_records(db, workspace)).month(month)
    return f"Left at the end of {month}: {euros(view.left)}."


def _session() -> DBSession:
    from app.core.db import SessionLocal

    return SessionLocal()


def planner_month(month: str = "") -> str:
    """
    A month's budget, spending, planned items and expenses, with their ids.
    """
    with _session() as db:
        _, ledger = _open(db)
    view = ledger.month(month or _today().isoformat()[:7])
    lines = [
        f"Month {view.month}: budget {euros(view.budget)}, spent {euros(view.spent)}, "
        f"still expected {euros(view.forecast - view.spent)}, left at the end {euros(view.left)}.",
        "Categories: " + ", ".join(str(item.data["name"]) for item in ledger.of("category")) + ".",
    ]
    for category, (spent, forecast) in sorted(view.categories.items(), key=lambda entry: -entry[1][1]):
        lines.append(f"- {ledger.category_name(category)}: spent {euros(spent)} of {euros(forecast)}")
    lines.append("Planned items:" if view.planned else "No planned items.")
    for state in view.planned:
        data = state.item.data
        kind = "ceiling" if data["limit"] else "paid once"
        lines.append(
            f"- {data['name']} ({ledger.category_name(data['category'])}, {kind}): {euros(data['amount'])}, "
            f"spent {euros(state.spent)}, left {euros(state.left)} [id {state.item.id}]"
        )
    lines.append("Expenses:" if view.expenses else "No expenses yet.")
    for item in reversed(view.expenses):
        data = item.data
        lines.append(
            f"- {data['date']} {data['name']} ({ledger.category_name(data['category'])}): "
            f"{euros(data['amount'])} [id {item.id}]"
        )
    return "\n".join(lines)


def planner_add_expense(name: str, amount: float, category: str = "", day: str = "") -> str:
    """
    Record something the owner spent.
    """
    day = day or _today().isoformat()
    with _session() as db:
        workspace, ledger = _open(db)
        chosen = _category(ledger, category) if category else ledger.last_category(name)
        plan = ledger.matching_plan(day[:7], name, chosen)
        chosen = chosen or (plan.data["category"] if plan else OTHER)
        record_id = _new_id("e")
        data = checked(
            record_id,
            "expense",
            {
                "date": day,
                "name": name,
                "category": chosen,
                "amount": _cents(amount),
                "plan": plan.id if plan else None,
            },
        )
        write(db, workspace, [(record_id, "expense", data)])
        counts = f", counted for '{plan.data['name']}'" if plan else ""
        return (
            f"Recorded: {data['name']}, {euros(data['amount'])}, {ledger.category_name(chosen)}, {day}{counts} "
            f"[id {record_id}]. {_left(db, workspace, day[:7])}"
        )


def planner_add_planned(name: str, amount: float, category: str = "", month: str = "", limit: bool = False) -> str:
    """
    Add something expected in a month: paid once, or a ceiling many expenses use up.
    """
    month = month or _today().isoformat()[:7]
    with _session() as db:
        workspace, ledger = _open(db)
        chosen = _category(ledger, category) if category else ledger.last_category(name) or OTHER
        record_id = _new_id("p")
        data = checked(
            record_id,
            "plan",
            {"month": month, "name": name, "category": chosen, "amount": _cents(amount), "limit": limit},
        )
        write(db, workspace, [(record_id, "plan", data)])
        return (
            f"Planned for {month}: {data['name']}, {euros(data['amount'])}, {ledger.category_name(chosen)} "
            f"[id {record_id}]. {_left(db, workspace, month)}"
        )


def planner_pay_planned(item: str, month: str = "") -> str:
    """
    Mark a planned item as paid, by its name or id.
    """
    today = _today()
    month = month or today.isoformat()[:7]
    with _session() as db:
        workspace, ledger = _open(db)
        planned = ledger.month(month).planned
        wanted = item.strip().casefold()
        found = [s for s in planned if s.item.id == item or s.item.data["name"].casefold() == wanted]
        found = found or [s for s in planned if wanted in s.item.data["name"].casefold()]
        if len(found) != 1:
            names = ", ".join(str(s.item.data["name"]) for s in (found or planned)) or "none"
            raise ValueError(f"'{item}' is not one planned item of {month}. Planned: {names}.")
        state = found[0]
        if state.left == 0:
            return f"{state.item.data['name']} was already paid."
        # A payment stays in the month it was planned for.
        day = today.isoformat() if today.isoformat().startswith(month) else f"{month}-01"
        record_id = _new_id("e")
        data = checked(
            record_id,
            "expense",
            {
                "date": day,
                "name": state.item.data["name"],
                "category": state.item.data["category"],
                "amount": state.left,
                "plan": state.item.id,
            },
        )
        write(db, workspace, [(record_id, "expense", data)])
        return f"Paid: {data['name']}, {euros(data['amount'])}, {day}. {_left(db, workspace, month)}"


def planner_set_budget(amount: float, month: str = "") -> str:
    """
    Set the budget of a month and of those after it that have none of their own.
    """
    month = month or _today().isoformat()[:7]
    with _session() as db:
        workspace, _ = _open(db)
        record_id = BUDGET_PREFIX + month
        write(db, workspace, [(record_id, "budget", checked(record_id, "budget", {"amount": _cents(amount)}))])
        return f"Budget from {month}: {euros(_cents(amount))}. {_left(db, workspace, month)}"


def planner_change(
    id: str,  # noqa: A002 - the name the model reads beside each record
    name: str = "",
    amount: Optional[float] = None,
    category: str = "",
    day: str = "",
) -> str:
    """
    Correct an expense or a planned item: only the fields given change.
    """
    with _session() as db:
        workspace, ledger = _open(db)
        item = _record(ledger, id)
        data = dict(item.data)
        if name:
            data["name"] = name
        if amount is not None:
            data["amount"] = _cents(amount)
        if category:
            data["category"] = _category(ledger, category)
        if day:
            if item.kind != "expense":
                raise ValueError("A planned item has a month, not a day.")
            data["date"] = day
        moved = item.kind == "expense" and (
            data["category"] != item.data["category"] or data["date"][:7] != item.data["date"][:7]
        )
        if moved:
            plan = ledger.matching_plan(data["date"][:7], data["name"], data["category"])
            data["plan"] = plan.id if plan else None
        data = checked(item.id, item.kind, data)
        if data == item.data:
            return "Nothing to change."
        write(db, workspace, [(item.id, item.kind, data)])
        month = data["date"][:7] if item.kind == "expense" else data["month"]
        return f"Changed: {data['name']}, {euros(data['amount'])}. {_left(db, workspace, month)}"


def planner_delete(id: str) -> str:  # noqa: A002 - the name the model reads beside each record
    """
    Delete an expense or a planned item.
    """
    with _session() as db:
        workspace, ledger = _open(db)
        item = _record(ledger, id)
        records: List[Tuple[str, str, Optional[Dict[str, Any]]]] = [(item.id, item.kind, None)]
        if item.kind == "plan":
            # What was spent on it stays, as spending outside the plan.
            records += [
                (e.id, "expense", {**e.data, "plan": None}) for e in ledger.of("expense") if e.data["plan"] == id
            ]
        write(db, workspace, records)
        month = item.data["date"][:7] if item.kind == "expense" else item.data["month"]
        return f"Deleted: {item.data['name']}, {euros(item.data['amount'])}. {_left(db, workspace, month)}"


class PlannerSkill(BuiltinSkill):
    _definition = SkillMetadata(
        name="planner", description="The owner's monthly expenses, shared with the ÆPlan app.", version="1.0.0"
    )

    @staticmethod
    def configured() -> bool:
        try:
            return in_use()
        except Exception as exc:  # noqa: BLE001 - an unreadable database means no planner yet, logged
            logger.debug("Planner not readable: %s", exc)
            return False

    @property
    def tools(self) -> List[Callable[..., Any]]:
        if not self.configured():
            return []
        return [
            planner_month,
            planner_add_expense,
            planner_add_planned,
            planner_pay_planned,
            planner_set_budget,
            planner_change,
            planner_delete,
        ]

    def get_tool_metadata(self) -> Dict[str, ToolMetadata]:
        if not self.configured():
            return {}

        meta = ToolFactory(EXAMPLES, permission=Permission.EXECUTE_SAFE_TOOL.value, max_runtime=15, max_output=12000)
        return tool_map(
            meta(
                "planner_month",
                "Read a month of the owner's expenses (spese): budget, spent, left, planned items and expenses with "
                "their ids.",
                RiskLevel.LOW,
                {"month": _MONTH},
                [],
                idempotent=True,
            ),
            meta(
                "planner_add_expense",
                "Record money the owner spent (ho speso). For something already in the plan use planner_pay_planned.",
                RiskLevel.LOW,
                {"name": _NAME, "amount": _AMOUNT, "category": _CATEGORY, "day": _DAY},
                ["name", "amount"],
            ),
            meta(
                "planner_add_planned",
                "Add an expected expense to a month (spesa prevista): paid once, or with limit=true a ceiling that "
                "many expenses use up.",
                RiskLevel.LOW,
                {
                    "name": _NAME,
                    "amount": _AMOUNT,
                    "category": _CATEGORY,
                    "month": _MONTH,
                    "limit": {"type": "boolean"},
                },
                ["name", "amount"],
            ),
            meta(
                "planner_pay_planned",
                "Mark a planned expense as paid (segna pagata), by its name or id.",
                RiskLevel.LOW,
                {"item": _NAME, "month": _MONTH},
                ["item"],
            ),
            meta(
                "planner_set_budget",
                "Set the budget of a month and of the following ones without their own.",
                RiskLevel.LOW,
                {"amount": _AMOUNT, "month": _MONTH},
                ["amount"],
            ),
            meta(
                "planner_change",
                "Correct the name, amount, category or day of an expense, or a planned item. Read the id with "
                "planner_month first.",
                RiskLevel.MEDIUM,
                {"id": _ID, "name": _NAME, "amount": _AMOUNT, "category": _CATEGORY, "day": _DAY},
                ["id"],
            ),
            meta(
                "planner_delete",
                "Delete an expense or a planned item. Read the id with planner_month first.",
                RiskLevel.HIGH,
                {"id": _ID},
                ["id"],
            ),
        )


def refresh_planner_tools() -> None:
    """Show the planner's tools once a device has sent its expenses."""
    from app.skills.registry import skill_registry

    if skill_registry.get_skill("planner") is None or skill_registry.get_tool_metadata("planner_month") is not None:
        return
    skill_registry.refresh_skill("planner")


def get_skill() -> BaseSkill:
    return PlannerSkill()


__all__ = [
    "PlannerSkill",
    "get_skill",
    "planner_add_expense",
    "planner_add_planned",
    "planner_change",
    "planner_delete",
    "planner_month",
    "planner_pay_planned",
    "planner_set_budget",
    "refresh_planner_tools",
]
