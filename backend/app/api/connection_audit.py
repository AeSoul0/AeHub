"""
@file backend/app/api/connection_audit.py
@description Record successful account and MCP sign-in changes in the control-plane audit log.
"""

from __future__ import annotations

import json
from typing import Any, Dict


def audit_connection(owner_id: str, workspace_id: str, tool_name: str, detail: Dict[str, Any]) -> None:
    from app.core.db import SessionLocal
    from app.runtime.audit_chain import append_audit_record

    with SessionLocal() as db:
        append_audit_record(
            db,
            session_id="control-plane",
            principal_id=owner_id or "owner",
            workspace_id=workspace_id,
            tool_name=tool_name,
            risk="medium",
            decision="ALLOW",
            success=True,
            execution_result=json.dumps(detail, sort_keys=True),
        )
