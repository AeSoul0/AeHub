"""
@file backend/app/planner/records.py
@description What a planner record may hold, by kind (ADR-122). The same
checks for what a device sends and for what Aurora writes.

Amounts are whole cents. An expense may count for a planned item (`plan`);
a planned item is paid once, or is a ceiling (`limit`) many expenses use up.
"""

from __future__ import annotations

from datetime import date
from typing import Annotated, Any, Dict, Literal, Optional, Type

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, field_validator

Kind = Literal["category", "budget", "plan", "expense", "preset"]

MAX_CENTS = 9_999_999_999
BUDGET_PREFIX = "budget:"

RecordId = Annotated[str, StringConstraints(pattern=r"^[A-Za-z0-9_:.-]{1,64}$")]
Month = Annotated[str, StringConstraints(pattern=r"^[0-9]{4}-(0[1-9]|1[0-2])$")]
Name = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=80)]
Cents = Annotated[int, Field(strict=True, ge=1, le=MAX_CENTS)]


class _Data(BaseModel):
    model_config = ConfigDict(extra="forbid")


class CategoryData(_Data):
    name: Name
    color: Annotated[str, StringConstraints(pattern=r"^#[0-9a-fA-F]{6}$")]


class BudgetData(_Data):
    """The record's id is `budget:` and the month it starts from."""

    amount: Annotated[int, Field(strict=True, ge=0, le=MAX_CENTS)]


class PlanData(_Data):
    month: Month
    name: Name
    category: RecordId
    amount: Cents
    limit: bool


class ExpenseData(_Data):
    date: str
    name: Name
    category: RecordId
    amount: Cents
    plan: Optional[RecordId] = None

    @field_validator("date")
    @classmethod
    def _real_day(cls, value: str) -> str:
        if len(value) != 10 or date.fromisoformat(value).isoformat() != value:
            raise ValueError("a day is written YYYY-MM-DD")
        return value


class PresetData(_Data):
    name: Name
    category: RecordId
    amount: Cents


DATA_BY_KIND: Dict[str, Type[_Data]] = {
    "category": CategoryData,
    "budget": BudgetData,
    "plan": PlanData,
    "expense": ExpenseData,
    "preset": PresetData,
}


def checked(record_id: str, kind: str, data: Dict[str, Any]) -> Dict[str, Any]:
    """The record's data, cleaned; ValueError when it is not what its kind holds."""
    if (kind == "budget") != record_id.startswith(BUDGET_PREFIX):
        raise ValueError("a budget's id is 'budget:' and its month")
    if kind == "budget":
        date.fromisoformat(record_id.removeprefix(BUDGET_PREFIX) + "-01")
    return DATA_BY_KIND[kind].model_validate(data).model_dump()


__all__ = ["BUDGET_PREFIX", "DATA_BY_KIND", "Kind", "MAX_CENTS", "Month", "Name", "RecordId", "checked"]
