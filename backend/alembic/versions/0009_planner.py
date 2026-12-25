"""
@file backend/alembic/versions/0009_planner.py
@description The month's expenses shared with the ÆPlan app (ADR-122).
"""

from alembic import op
from app.domain.models.planner import PlannerBook, PlannerRecord

revision = "0009"
down_revision = "0008"
branch_labels = None
depends_on = None


def upgrade() -> None:
    bind = op.get_bind()
    PlannerBook.__table__.create(bind, checkfirst=True)
    PlannerRecord.__table__.create(bind, checkfirst=True)


def downgrade() -> None:
    op.drop_table("planner_records")
    op.drop_table("planner_books")
