"""
@file backend/app/domain/models/__init__.py
@description Public model registry for the A.U.R.O.R.A. domain layer.

This module imports all SQLAlchemy model classes that must be registered on the
shared declarative Base before metadata creation. Keeping the imports centralized
ensures that runtime persistence models are included in database initialization
and migrations without introducing duplicate Base declarations.
"""

# Identity and workspace domain models.
# Audit and memory domain models.
from .audit import AuditLog

# Files of the working folder indexed for document search (M13).
from .documents import DocumentFile
from .identity import Base, RefreshToken, RoleEnum, Session, User, Workspace, WorkspaceMembership
from .memory import MemoryChunk
from .notification import Notification, NotificationReceipt
from .planner import PlannerBook, PlannerRecord

# Runtime persistence models.
# Aliasing AgentRun avoids a naming collision with the Pydantic AgentRun model
# used by the orchestration layer.
from .runtime_state import AgentRun as RuntimeAgentRun
from .runtime_state import Budget, IdempotencyKey, MonthlySpend

# Settings edited from the Control Plane (M12).
from .settings import AppSetting

# Skills imported as SKILL.md files (F5).
from .skills import ImportedSkill

# Keys changed from the Control Plane, encrypted (Z5).
from .vault import VaultSecret

__all__ = [
    "Base",
    "Workspace",
    "User",
    "WorkspaceMembership",
    "Session",
    "RefreshToken",
    "RoleEnum",
    "AuditLog",
    "MemoryChunk",
    "Notification",
    "NotificationReceipt",
    "PlannerBook",
    "PlannerRecord",
    "RuntimeAgentRun",
    "IdempotencyKey",
    "Budget",
    "MonthlySpend",
    "AppSetting",
    "DocumentFile",
    "VaultSecret",
    "ImportedSkill",
]
