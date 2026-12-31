"""018 — durable Prime projects and project tasks."""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "018"
down_revision = "017"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "pamasmma_projects",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("user_id", sa.String(255), nullable=False),
        sa.Column("name", sa.String(120), nullable=False),
        sa.Column("description", sa.Text(), nullable=False, server_default=""),
        sa.Column("status", sa.String(20), nullable=False, server_default="active"),
        sa.Column("color", sa.String(20), nullable=False, server_default="gold"),
        sa.Column("metadata", postgresql.JSONB(), nullable=False, server_default=sa.text("'{}'::jsonb")),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.CheckConstraint("status IN ('active','paused','completed','archived')", name="ck_pamasmma_project_status"),
        sa.CheckConstraint("color IN ('gold','violet','blue','green')", name="ck_pamasmma_project_color"),
    )
    op.create_index("ix_pamasmma_projects_user_id", "pamasmma_projects", ["user_id"])
    op.create_index("ix_pamasmma_projects_user_updated", "pamasmma_projects", ["user_id", "updated_at"])

    op.create_table(
        "pamasmma_project_tasks",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("project_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("pamasmma_projects.id", ondelete="CASCADE"), nullable=False),
        sa.Column("user_id", sa.String(255), nullable=False),
        sa.Column("title", sa.String(180), nullable=False),
        sa.Column("description", sa.Text(), nullable=False, server_default=""),
        sa.Column("status", sa.String(20), nullable=False, server_default="todo"),
        sa.Column("priority", sa.String(12), nullable=False, server_default="medium"),
        sa.Column("position", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("due_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.CheckConstraint("status IN ('todo','in_progress','done')", name="ck_pamasmma_project_task_status"),
        sa.CheckConstraint("priority IN ('low','medium','high')", name="ck_pamasmma_project_task_priority"),
    )
    op.create_index("ix_pamasmma_project_tasks_project_id", "pamasmma_project_tasks", ["project_id"])
    op.create_index("ix_pamasmma_project_tasks_user_id", "pamasmma_project_tasks", ["user_id"])
    op.create_index("ix_pamasmma_project_tasks_user_project", "pamasmma_project_tasks", ["user_id", "project_id"])

    for table in ("pamasmma_projects", "pamasmma_project_tasks"):
        op.execute(f'ALTER TABLE public."{table}" ENABLE ROW LEVEL SECURITY')


def downgrade() -> None:
    op.drop_index("ix_pamasmma_project_tasks_user_project", table_name="pamasmma_project_tasks")
    op.drop_index("ix_pamasmma_project_tasks_user_id", table_name="pamasmma_project_tasks")
    op.drop_index("ix_pamasmma_project_tasks_project_id", table_name="pamasmma_project_tasks")
    op.drop_table("pamasmma_project_tasks")
    op.drop_index("ix_pamasmma_projects_user_updated", table_name="pamasmma_projects")
    op.drop_index("ix_pamasmma_projects_user_id", table_name="pamasmma_projects")
    op.drop_table("pamasmma_projects")
