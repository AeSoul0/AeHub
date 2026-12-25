"""
@file backend/app/planner/ledger.py
@description The month's sums, as the ÆPlan app works them out (ADR-122).

What is left at the end of a month is the budget less the forecast: for a
planned item, its amount or what was spent on it if that is more; for an
expense that counts for no planned item, its own amount. Change it together
with `Ledger.summary` in the app's lib/model.dart.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Dict, Iterable, List, Optional

from app.domain.models.planner import PlannerRecord
from app.planner.records import BUDGET_PREFIX

OTHER = "altro"


@dataclass(frozen=True)
class Item:
    id: str
    kind: str
    data: Dict[str, Any]


@dataclass(frozen=True)
class PlannedState:
    item: Item
    spent: int

    @property
    def left(self) -> int:
        return max(0, int(self.item.data["amount"]) - self.spent)

    @property
    def forecast(self) -> int:
        return max(int(self.item.data["amount"]), self.spent)


@dataclass
class MonthView:
    month: str
    budget: int
    planned: List[PlannedState]
    expenses: List[Item]
    # Category id -> [spent, forecast].
    categories: Dict[str, List[int]] = field(default_factory=dict)

    @property
    def spent(self) -> int:
        return sum(spent for spent, _ in self.categories.values())

    @property
    def forecast(self) -> int:
        return sum(forecast for _, forecast in self.categories.values())

    @property
    def left(self) -> int:
        return self.budget - self.forecast


class Ledger:
    def __init__(self, records: Iterable[PlannerRecord]) -> None:
        self.items = {row.id: Item(row.id, row.kind, row.data) for row in records if row.data is not None}

    def of(self, kind: str) -> List[Item]:
        return [item for item in self.items.values() if item.kind == kind]

    def category_name(self, category_id: str) -> str:
        item = self.items.get(category_id)
        return str(item.data["name"]) if item is not None and item.kind == "category" else "Altro"

    def find_category(self, text: str) -> Optional[str]:
        wanted = text.strip().casefold()
        for item in self.of("category"):
            if wanted in (item.id.casefold(), str(item.data["name"]).casefold()):
                return item.id
        return None

    def budget(self, month: str) -> int:
        """The month's own budget, or the latest one set before it."""
        months = {item.id.removeprefix(BUDGET_PREFIX): int(item.data["amount"]) for item in self.of("budget")}
        past = [key for key in months if key <= month]
        return months[max(past)] if past else 0

    def month(self, month: str) -> MonthView:
        expenses = [item for item in self.of("expense") if item.data["date"].startswith(month)]
        planned = [
            PlannedState(item, sum(e.data["amount"] for e in expenses if e.data["plan"] == item.id))
            for item in self.of("plan")
            if item.data["month"] == month
        ]
        view = MonthView(month, self.budget(month), planned, sorted(expenses, key=lambda e: e.data["date"]))

        def add(category: str, spent: int, forecast: int) -> None:
            known = category if self.items.get(category) is not None else OTHER
            total = view.categories.setdefault(known, [0, 0])
            total[0] += spent
            total[1] += forecast

        for state in planned:
            add(state.item.data["category"], state.spent, state.forecast)
        linked = {state.item.id for state in planned}
        for expense in expenses:
            if expense.data["plan"] not in linked:
                add(expense.data["category"], expense.data["amount"], expense.data["amount"])
        return view

    def matching_plan(self, month: str, name: str, category: Optional[str]) -> Optional[Item]:
        """The planned item an expense uses up: the one of that name, else its category's ceiling."""
        here = [item for item in self.of("plan") if item.data["month"] == month]
        for item in here:
            if item.data["name"].casefold() == name.casefold():
                return item
        return next((i for i in here if i.data["limit"] and i.data["category"] == category), None)

    def last_category(self, name: str) -> Optional[str]:
        """The category the same name had last."""
        same = [i for i in self.of("expense") + self.of("plan") if i.data["name"].casefold() == name.casefold()]
        return max(same, key=lambda i: str(i.data.get("date", i.data.get("month")))).data["category"] if same else None


def euros(cents: int) -> str:
    return f"{'-' if cents < 0 else ''}€{abs(cents) // 100}.{abs(cents) % 100:02d}"


__all__ = ["Item", "Ledger", "MonthView", "OTHER", "PlannedState", "euros"]
