"""
@file tests/agent_engine/test_budget.py
@description Unit tests for the persistent BudgetManager.

The tests cover budget creation, non-mutating preflight checks, successful
atomic consumption, and overspending rejection.
"""

from unittest.mock import patch

import pytest

from app.agent_engine.budget import BudgetManager
from app.domain.models.runtime_state import Budget


@pytest.fixture
def db():
    with patch("app.agent_engine.budget.SessionLocal") as session:
        yield session.return_value.__enter__.return_value


@pytest.fixture
def budget_db(db):
    query = db.query.return_value.filter.return_value
    query.first.return_value = Budget(principal_id="user_1", max_budget=10.0, consumed_budget=2.0)
    return db


def locked_budget(db, consumed):
    budget = Budget(principal_id="user_1", max_budget=10.0, consumed_budget=consumed)
    query = db.query.return_value.filter.return_value.with_for_update.return_value
    query.first.return_value = budget
    return budget


def test_get_budget_creates_if_not_exists(db):
    db.query.return_value.filter.return_value.first.return_value = None

    budget = BudgetManager.get_budget("user_1")

    assert budget.principal_id == "user_1"
    assert budget.max_budget == 10.0
    assert budget.consumed_budget == 0.0
    db.add.assert_called_once()
    db.commit.assert_called_once()
    db.refresh.assert_called_once()


def test_available_budget_is_read_only(budget_db):
    assert BudgetManager.available("user_1") == 8.0
    budget_db.add.assert_not_called()
    budget_db.commit.assert_not_called()


def test_check_budget_returns_true_when_affordable(budget_db):
    assert BudgetManager.check_budget("user_1", 8.0) is True
    assert BudgetManager.check_budget("user_1", 8.01) is False


def test_consume_budget_success(db):
    budget = locked_budget(db, consumed=2.0)

    assert BudgetManager.consume("user_1", 3.0) is True
    assert budget.consumed_budget == 5.0
    db.commit.assert_called_once()


def test_consume_budget_exceeds(db):
    budget = locked_budget(db, consumed=9.0)

    assert BudgetManager.consume("user_1", 2.0) is False
    assert budget.consumed_budget == 9.0
    db.rollback.assert_called_once()
    db.commit.assert_not_called()


def test_negative_budget_amount_is_rejected():
    with patch("app.agent_engine.budget.SessionLocal") as session:
        with pytest.raises(ValueError, match="(?i)cannot be negative"):
            BudgetManager.check_budget("user_1", -1.0)
        session.assert_not_called()
