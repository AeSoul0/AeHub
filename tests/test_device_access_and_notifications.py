"""
@file tests/test_device_access_and_notifications.py
@description Device enrollment, individual revocation, their audit, and durable notification delivery.
"""

import json
from datetime import timedelta
from unittest.mock import AsyncMock

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.api import access_devices, auth, notifications
from app.core import db as database
from app.core import login_guard
from app.core.clock import utc_now
from app.domain.models.audit import ApprovalRecord, AuditChainLink, AuditLog
from app.domain.models.identity import Base, DeviceCredential, Session, User, Workspace, WorkspaceMembership
from app.domain.models.notification import Notification, NotificationReceipt
from app.instant import reminders
from app.runtime.audit_chain import verify_audit_chain


@pytest.fixture
def api(tmp_path, monkeypatch):
    engine = create_engine(f"sqlite:///{tmp_path / 'devices.sqlite3'}")
    models = [
        Workspace,
        User,
        WorkspaceMembership,
        DeviceCredential,
        Session,
        Notification,
        NotificationReceipt,
        ApprovalRecord,
        AuditLog,
        AuditChainLink,
    ]
    Base.metadata.create_all(engine, tables=[model.__table__ for model in models])
    factory = sessionmaker(bind=engine, autoflush=False)
    monkeypatch.setattr(database, "SessionLocal", factory)
    monkeypatch.setattr(login_guard, "blocked_for", AsyncMock(return_value=0))
    monkeypatch.setattr(login_guard, "record_failure", AsyncMock(return_value=0))
    monkeypatch.setattr(login_guard, "record_success", AsyncMock())
    app = FastAPI()
    for router in (auth.router, auth.client_router, access_devices.router, notifications.router):
        app.include_router(router)
    yield app
    engine.dispose()


def _owner(app):
    client = TestClient(app)
    assert client.post("/api/auth/login", json={"key": auth.settings.AEHUB_SECRET_KEY}).status_code == 200
    return client


def _enroll(owner, name):
    reply = owner.post("/api/system/access-devices", json={"name": name, "confirm": True})
    assert reply.status_code == 201 and reply.headers["Cache-Control"] == "no-store"
    return reply.json()


def _device(app, enrolled):
    client = TestClient(app)
    result = client.post("/api/v1/session", json={"key": enrolled["key"]})
    assert result.status_code == 200
    assert "HttpOnly" in result.headers["Set-Cookie"]
    return client


def test_revoking_one_credential_closes_its_sessions_only(api):
    owner = _owner(api)
    assert owner.post("/api/system/access-devices", json={"name": "Phone"}).status_code == 428
    phone, watch = (_enroll(owner, name) for name in ("Phone", "Watch"))
    phone_client, watch_client = _device(api, phone), _device(api, watch)
    assert phone_client.post("/api/system/access-devices", json={"name": "Other", "confirm": True}).status_code == 403
    devices = owner.get("/api/system/access-devices").json()
    assert all(device["last_used_at"] and "key" not in device for device in devices)
    with database.SessionLocal() as db:
        assert phone["key"] != db.get(DeviceCredential, phone["device"]["id"]).token_hash
    assert owner.delete(f"/api/system/access-devices/{phone['device']['id']}").json() == {"revoked": True}
    assert phone_client.get("/api/auth/verify").status_code == 401
    assert phone_client.post("/api/v1/session", json={"key": phone["key"]}).status_code == 401
    assert watch_client.get("/api/auth/verify").status_code == owner.get("/api/auth/verify").status_code == 200


def test_enrolling_signing_in_and_revoking_a_device_are_audited(api):
    owner = _owner(api)
    phone = _enroll(owner, "Phone")
    _device(api, phone)
    assert owner.delete(f"/api/system/access-devices/{phone['device']['id']}").status_code == 200
    # A wrong key signs nothing in and writes nothing.
    TestClient(api).post("/api/v1/session", json={"key": phone["key"]})

    with database.SessionLocal() as db:
        records = db.query(AuditLog).order_by(AuditLog.timestamp, AuditLog.id).all()
        by_action = {record.tool_name: record for record in records}
        assert [record.tool_name for record in records].count("access_device.login") == 1
        assert set(by_action) == {"access_device.enroll", "access_device.login", "access_device.revoke"}
        assert (by_action["access_device.enroll"].risk, by_action["access_device.revoke"].risk) == ("high", "high")
        for record in records:
            result = json.loads(record.execution_result)
            assert result["device_id"] == phone["device"]["id"] and result["name"] == "Phone"
            assert phone["key"] not in record.execution_result
        assert json.loads(by_action["access_device.revoke"].execution_result)["sessions_closed"] == 1
        assert verify_audit_chain(db).valid is True


@pytest.mark.asyncio
async def test_restart_and_receipts_keep_a_reminder_available_once_per_device(api, monkeypatch):
    owner = _owner(api)
    phone = _device(api, _enroll(owner, "Phone"))
    workspace = owner.get("/api/auth/verify").json()["workspace_id"]
    scheduled = reminders.schedule("Water plants", utc_now() + timedelta(minutes=5), "original-session", workspace)
    assert owner.get("/api/v1/notifications").json() == []
    with database.SessionLocal() as db:
        record = db.get(Notification, scheduled.id)
        record.due_at = utc_now() - timedelta(seconds=1)
        db.commit()
    publish = AsyncMock(side_effect=RuntimeError)
    monkeypatch.setattr(reminders.event_bus, "publish", publish)
    await reminders.announce_due()
    await reminders.announce_due()
    publish.assert_awaited_once()
    notice = owner.get("/api/v1/notifications").json()[0]
    assert notice["text"] == "Water plants"
    receipt = f"/api/v1/notifications/{notice['id']}/receipt"
    assert owner.put(receipt).json() == {"accepted": True}
    assert owner.put(receipt).json() == {"accepted": False}
    assert owner.get("/api/v1/notifications").json() == []
    assert phone.get("/api/v1/notifications").json() == [notice]
    assert phone.put(receipt).json() == {"accepted": True}


def test_expired_or_decided_approvals_do_not_alert_devices(api):
    owner = _owner(api)
    workspace = owner.get("/api/auth/verify").json()["workspace_id"]
    with database.SessionLocal() as db:
        for notice_id, minutes, decision in (("current", 5, None), ("expired", -1, None), ("decided", 5, "ALLOW")):
            db.add(
                ApprovalRecord(
                    id=notice_id,
                    session_id="run-session",
                    workspace_id=workspace,
                    tool="example",
                    arguments_hash="hash",
                    requested_by="owner",
                    risk="high",
                    expires_at=utc_now() + timedelta(minutes=minutes),
                    decision=decision,
                )
            )
        db.commit()
    assert [notice["id"] for notice in owner.get("/api/v1/notifications").json()] == ["approval:current"]
    assert owner.put("/api/v1/notifications/approval:expired/receipt").status_code == 404
    assert owner.put("/api/v1/notifications/approval:current/receipt").json() == {"accepted": True}
