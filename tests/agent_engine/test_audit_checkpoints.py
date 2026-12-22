"""
@file tests/agent_engine/test_audit_checkpoints.py
@description Z5 (ADR-064): signed checkpoints of the audit chain.

Someone with write access to the database can rewrite rows and recompute
every hash: the chain alone still verifies. The checkpoints, signed with a
key that is not in the database, do not.
"""

from __future__ import annotations

import pytest

from app.core.vault import new_vault_key
from app.domain.models.audit import AuditChainLink, AuditLog
from app.runtime import audit_chain
from app.runtime.audit_chain import CHECKPOINT_EVERY, append_audit_record, compute_record_hash, verify_audit_chain


@pytest.fixture
def signing(monkeypatch):
    monkeypatch.setenv("AEHUB_VAULT_KEY", new_vault_key())
    audit_chain.checkpoint_key.cache_clear()
    yield
    audit_chain.checkpoint_key.cache_clear()


@pytest.fixture
def unsigned(monkeypatch):
    monkeypatch.delenv("AEHUB_VAULT_KEY", raising=False)
    monkeypatch.setattr("app.desktop.launch.secret_store", lambda: None)
    audit_chain.checkpoint_key.cache_clear()
    yield
    audit_chain.checkpoint_key.cache_clear()


def _append(db, n: int) -> None:
    for i in range(n):
        append_audit_record(
            db, session_id="s", principal_id="p", workspace_id="w", tool_name=f"t{i}", success=True, decision="ALLOW"
        )


def _rewrite_from(db, seq: int) -> None:
    """What an attacker with the database can do: change a row, recompute every hash after it."""
    links = db.query(AuditChainLink).order_by(AuditChainLink.seq).all()
    prev = links[seq - 2].record_hash if seq > 1 else audit_chain.GENESIS_HASH
    for link in links[seq - 1 :]:
        record = db.query(AuditLog).filter(AuditLog.id == link.audit_id).one()
        if link.seq == seq:
            record.decision = "DENY"
        link.prev_hash = prev
        link.record_hash = compute_record_hash(prev, record)
        prev = link.record_hash
    db.commit()


def test_every_hundredth_link_is_signed(db_session_factory, signing):
    with db_session_factory() as db:
        _append(db, CHECKPOINT_EVERY * 2 + 5)
        signed = [link.seq for link in db.query(AuditChainLink).filter(AuditChainLink.checkpoint_mac.isnot(None))]
        result = verify_audit_chain(db)

    assert signed == [CHECKPOINT_EVERY, CHECKPOINT_EVERY * 2]
    assert result.valid and result.signed_through == CHECKPOINT_EVERY * 2


def test_a_rewritten_chain_fails_at_the_first_checkpoint_after_it(db_session_factory, signing):
    with db_session_factory() as db:
        _append(db, CHECKPOINT_EVERY * 2 + 5)
        _rewrite_from(db, 150)
        result = verify_audit_chain(db)

    assert not result.valid
    assert (result.broken_at_seq, result.reason) == (CHECKPOINT_EVERY * 2, "checkpoint signature invalid")
    assert result.signed_through == CHECKPOINT_EVERY


def test_dropping_the_signatures_after_a_rewrite_is_caught(db_session_factory, signing):
    with db_session_factory() as db:
        _append(db, CHECKPOINT_EVERY * 2 + 5)
        _rewrite_from(db, 150)
        db.query(AuditChainLink).filter(AuditChainLink.seq > 150).update({"checkpoint_mac": None})
        db.commit()
        result = verify_audit_chain(db)

    assert (result.valid, result.reason) == (False, "checkpoint signature missing")


def test_without_the_key_the_same_rewrite_passes(db_session_factory, unsigned):
    """Why the key: the hashes alone cannot see it."""
    with db_session_factory() as db:
        _append(db, CHECKPOINT_EVERY + 5)
        _rewrite_from(db, 50)
        result = verify_audit_chain(db)

    assert result.valid and result.signed_through is None


def test_the_desktop_app_keeps_its_own_key_in_the_keyring(monkeypatch):
    class Store:
        def __init__(self):
            self.values = {}

        def get(self, key):
            return self.values.get(key)

        def set(self, key, value):
            self.values[key] = value

    store = Store()
    monkeypatch.delenv("AEHUB_VAULT_KEY", raising=False)
    monkeypatch.setattr("app.desktop.launch.secret_store", lambda: store)
    audit_chain.checkpoint_key.cache_clear()
    try:
        first = audit_chain.checkpoint_key()
        audit_chain.checkpoint_key.cache_clear()
        assert first is not None and audit_chain.checkpoint_key() == first
        assert audit_chain.AUDIT_KEY in store.values
    finally:
        audit_chain.checkpoint_key.cache_clear()
