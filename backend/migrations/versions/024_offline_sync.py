"""024 — idempotent offline sync operation ledger."""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "024"
down_revision = "023"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "pamasmma_sync_operations",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("user_id", sa.String(255), nullable=False),
        sa.Column("client_operation_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("kind", sa.String(40), nullable=False),
        sa.Column("payload", postgresql.JSONB(), nullable=False),
        sa.Column("status", sa.String(20), nullable=False, server_default="queued"),
        sa.Column("result", postgresql.JSONB(), nullable=True),
        sa.Column("conflict_data", postgresql.JSONB(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.UniqueConstraint("user_id", "client_operation_id", name="uq_prime_sync_operation_id"),
        sa.CheckConstraint("kind IN ('contact_create','project_task_status')", name="ck_prime_sync_kind"),
        sa.CheckConstraint("status IN ('queued','applied','conflict','rejected')", name="ck_prime_sync_status"),
    )
    op.create_index("ix_prime_sync_user_status", "pamasmma_sync_operations", ["user_id", "status", "created_at"])
    op.execute('ALTER TABLE public."pamasmma_sync_operations" ENABLE ROW LEVEL SECURITY')


def downgrade() -> None:
    op.drop_table("pamasmma_sync_operations")
