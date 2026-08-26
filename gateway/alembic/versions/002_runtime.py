"""Runtime columns for chat runs.

Revision ID: 002_runtime
Revises: 001_initial
Create Date: 2026-08-25
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "002_runtime"
down_revision: Union[str, Sequence[str], None] = "001_initial"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("messages", sa.Column("conversation_id", sa.Uuid(), nullable=True))
    op.create_index("ix_messages_conversation_id", "messages", ["conversation_id"])
    op.add_column("agent_runs", sa.Column("conversation_id", sa.Uuid(), nullable=True))
    op.add_column("agent_runs", sa.Column("thread_id", sa.Uuid(), nullable=True))
    op.add_column("agent_runs", sa.Column("input", sa.Text(), nullable=True))
    op.add_column("agent_runs", sa.Column("error", sa.Text(), nullable=True))
    op.create_index("ix_agent_runs_conversation_id", "agent_runs", ["conversation_id"])


def downgrade() -> None:
    op.drop_index("ix_agent_runs_conversation_id", table_name="agent_runs")
    op.drop_column("agent_runs", "error")
    op.drop_column("agent_runs", "input")
    op.drop_column("agent_runs", "thread_id")
    op.drop_column("agent_runs", "conversation_id")
    op.drop_index("ix_messages_conversation_id", table_name="messages")
    op.drop_column("messages", "conversation_id")
