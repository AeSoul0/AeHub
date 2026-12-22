"""
@file tests/agent_engine/test_barge_in.py
@description Z6 (ADR-066): the setting that lets the speaker interrupt a
spoken answer, and its place in GET /api/interface (the Nucleo reads it).
"""

from __future__ import annotations

import pytest

from app.core.interface import interface_state
from app.core.runtime_config import replace_stored
from app.core.settings_service import SettingsValidationError, validate_changes


@pytest.fixture(autouse=True)
def stored():
    replace_stored({})
    yield
    replace_stored({})


def test_on_by_default_and_off_when_chosen():
    assert interface_state()["voice"]["barge_in"] is True
    replace_stored({"AEHUB_BARGE_IN": "off"})
    assert interface_state()["voice"]["barge_in"] is False


def test_only_on_or_off():
    assert validate_changes({"AEHUB_BARGE_IN": "off"}) == {"AEHUB_BARGE_IN": "off"}
    with pytest.raises(SettingsValidationError) as refused:
        validate_changes({"AEHUB_BARGE_IN": "sometimes"})
    assert "AEHUB_BARGE_IN" in refused.value.errors
