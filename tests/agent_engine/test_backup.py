"""
@file tests/agent_engine/test_backup.py
@description Z5 (ADR-060): the encrypted backup of the database and its restore.

- the file reads nothing without the passphrase, and a changed byte or a
  wrong passphrase refuses it whole;
- a restore brings back every row, of every type, and closes the sessions;
- a backup of another schema revision is refused before anything changes.
"""

from __future__ import annotations

import gzip

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.api.auth import open_admin_session
from app.core.db import Base
from app.domain.models import AppSetting, Session, User
from app.domain.models.vault import VaultSecret
from app.system import backup

PASSPHRASE = "cavallo batteria graffetta"
FAST = 2**14


@pytest.fixture
def engine():
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    with sessionmaker(bind=engine)() as db:
        open_admin_session(db)
        db.add(AppSetting(key="AEHUB_MONTHLY_BUDGET", value="30", updated_by="owner"))
        db.add(VaultSecret(name="GROQ_API_KEY", sealed=bytes(range(40))))
        db.commit()
    return engine


def _make(engine, revision="0004") -> bytes:
    with engine.begin() as connection:
        return backup.create_backup(connection, PASSPHRASE, revision, n=FAST)


def test_the_file_shows_nothing_without_the_passphrase(engine):
    data = _make(engine)
    header = backup.read_header(data)
    assert header["revision"] == "0004" and header["tables"]["app_settings"] == 1
    assert "sessions" not in header["tables"]
    # Neither the rows nor their compressed form are readable.
    assert b"AEHUB_MONTHLY_BUDGET" not in data and gzip.compress(b"AEHUB")[:4] not in data[200:]

    with pytest.raises(backup.BackupError, match="Wrong passphrase"):
        backup.open_backup(data, "un'altra passphrase lunga")
    changed = bytearray(data)
    changed[-5] ^= 1
    with pytest.raises(backup.BackupError, match="Wrong passphrase, or the file was changed"):
        backup.open_backup(bytes(changed), PASSPHRASE)
    # The header is covered too: a changed row count is a changed file.
    forged = data.replace(b'"app_settings": 1', b'"app_settings": 9')
    with pytest.raises(backup.BackupError):
        backup.open_backup(forged, PASSPHRASE)
    with pytest.raises(backup.BackupError, match="not an ÆHub backup"):
        backup.read_header(b"PK\x03\x04 a zip file")


def test_a_short_passphrase_is_refused(engine):
    with engine.begin() as connection, pytest.raises(backup.BackupError, match="at least 12"):
        backup.create_backup(connection, "corta", "0004", n=FAST)


def test_a_restore_brings_back_every_row_and_closes_the_sessions(engine):
    data = _make(engine)
    with sessionmaker(bind=engine)() as db:
        before = {
            "user": db.execute(select(User.id, User.created_at)).one(),
            "vault": db.get(VaultSecret, "GROQ_API_KEY").sealed,
        }
        # Changes after the backup: they go.
        db.get(AppSetting, "AEHUB_MONTHLY_BUDGET").value = "999"
        db.add(AppSetting(key="AEHUB_RUN_MAX_COST", value="5"))
        db.commit()
        assert db.query(Session).count() == 1

    with engine.begin() as connection:
        restored = backup.restore_backup(connection, data, PASSPHRASE, "0004")

    assert restored["app_settings"] == 1 and restored["users"] == 1
    with sessionmaker(bind=engine)() as db:
        assert [(row.key, row.value) for row in db.query(AppSetting)] == [("AEHUB_MONTHLY_BUDGET", "30")]
        assert db.execute(select(User.id, User.created_at)).one() == before["user"]
        assert db.get(VaultSecret, "GROQ_API_KEY").sealed == before["vault"]
        assert db.query(Session).count() == 0


def test_a_backup_of_another_revision_changes_nothing(engine):
    data = _make(engine, revision="0003")
    with engine.begin() as connection, pytest.raises(backup.BackupError, match="database version 0003"):
        backup.restore_backup(connection, data, PASSPHRASE, "0004")
    with sessionmaker(bind=engine)() as db:
        assert db.query(Session).count() == 1


def test_a_wrong_passphrase_changes_nothing(engine):
    data = _make(engine)
    with engine.begin() as connection, pytest.raises(backup.BackupError):
        backup.restore_backup(connection, data, "non è la passphrase giusta", "0004")
    with sessionmaker(bind=engine)() as db:
        assert db.query(AppSetting).count() == 1


def test_the_routes_need_the_owner_and_a_confirmation(engine, monkeypatch):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    from app.api import backup as backup_api
    from app.core.security import Principal, RoleEnum, resolve_principal

    monkeypatch.setattr("app.core.db.SessionLocal", sessionmaker(bind=engine))
    monkeypatch.setattr(backup, "SCRYPT_N", FAST)
    monkeypatch.setattr(backup.create_backup, "__defaults__", (FAST,))
    app = FastAPI()
    app.include_router(backup_api.router)
    owner = Principal(id="owner", role=RoleEnum.ADMIN, workspace_id="default-workspace")
    who = {"principal": Principal(id="guest", role=RoleEnum.USER, workspace_id="default-workspace")}
    app.dependency_overrides[resolve_principal] = lambda: who["principal"]
    client = TestClient(app)

    assert client.post("/api/system/backup", json={"passphrase": PASSPHRASE}).status_code == 403
    who["principal"] = owner
    assert client.post("/api/system/backup", json={"passphrase": "corta"}).status_code == 422

    made = client.post("/api/system/backup", json={"passphrase": PASSPHRASE})
    assert made.status_code == 200 and made.content.startswith(backup.MAGIC)
    assert 'filename="aehub-backup-' in made.headers["content-disposition"]

    files = {"file": ("b.aehub", made.content)}
    assert client.post("/api/system/backup/restore", files=files, data={"passphrase": PASSPHRASE}).status_code == 428
    wrong = client.post(
        "/api/system/backup/restore", files=files, data={"passphrase": "sbagliata sbagliata", "confirm": "true"}
    )
    assert wrong.status_code == 422
    done = client.post("/api/system/backup/restore", files=files, data={"passphrase": PASSPHRASE, "confirm": "true"})
    assert done.status_code == 200 and done.json()["tables"]["app_settings"] == 1
    assert "aehub_session_token" in done.headers.get("set-cookie", "")
