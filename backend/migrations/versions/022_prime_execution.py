"""022 — durable Prime background jobs, agent runs and governance approvals."""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "022"
down_revision = "021"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "pamasmma_background_jobs",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("user_id", sa.String(255), nullable=False),
        sa.Column("kind", sa.String(40), nullable=False),
        sa.Column("objective", sa.String(2000), nullable=False),
        sa.Column("status", sa.String(24), nullable=False, server_default="queued"),
        sa.Column("priority", sa.Integer(), nullable=False, server_default="50"),
        sa.Column("payload", postgresql.JSONB(), nullable=False, server_default=sa.text("'{}'::jsonb")),
        sa.Column("result", postgresql.JSONB(), nullable=True),
        sa.Column("error_code", sa.String(80), nullable=True),
        sa.Column("attempts", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("max_attempts", sa.Integer(), nullable=False, server_default="3"),
        sa.Column("run_after", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("lease_owner", sa.String(160), nullable=True),
        sa.Column("lease_until", sa.DateTime(timezone=True), nullable=True),
        sa.Column("idempotency_key", sa.String(160), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint("status IN ('queued','running','waiting_approval','retrying','completed','failed','cancelled')", name="ck_prime_job_status"),
        sa.CheckConstraint("priority BETWEEN 1 AND 100", name="ck_prime_job_priority"),
        sa.CheckConstraint("attempts >= 0 AND max_attempts BETWEEN 1 AND 10", name="ck_prime_job_attempts"),
    )
    op.create_index("ix_prime_jobs_claim", "pamasmma_background_jobs", ["status", "run_after", "priority", "created_at"])
    op.create_index("ix_prime_jobs_user", "pamasmma_background_jobs", ["user_id", "created_at"])
    op.create_unique_constraint("uq_prime_job_idempotency", "pamasmma_background_jobs", ["user_id", "idempotency_key"])

    op.create_table(
        "pamasmma_agent_runs",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("job_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("pamasmma_background_jobs.id", ondelete="CASCADE"), nullable=False),
        sa.Column("user_id", sa.String(255), nullable=False),
        sa.Column("agent_name", sa.String(80), nullable=False),
        sa.Column("step_key", sa.String(120), nullable=False),
        sa.Column("status", sa.String(24), nullable=False, server_default="planned"),
        sa.Column("input_data", postgresql.JSONB(), nullable=False, server_default=sa.text("'{}'::jsonb")),
        sa.Column("output_data", postgresql.JSONB(), nullable=True),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.UniqueConstraint("job_id", "step_key", name="uq_prime_agent_run_step"),
        sa.CheckConstraint("status IN ('planned','running','waiting_approval','completed','failed','skipped')", name="ck_prime_agent_run_status"),
    )
    op.create_index("ix_prime_agent_runs_user", "pamasmma_agent_runs", ["user_id", "created_at"])

    op.create_table(
        "pamasmma_execution_approvals",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("job_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("pamasmma_background_jobs.id", ondelete="CASCADE"), nullable=False),
        sa.Column("user_id", sa.String(255), nullable=False),
        sa.Column("action_type", sa.String(80), nullable=False),
        sa.Column("action_summary", sa.String(1000), nullable=False),
        sa.Column("status", sa.String(20), nullable=False, server_default="pending"),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("resolved_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.CheckConstraint("status IN ('pending','approved','rejected','expired')", name="ck_prime_approval_status"),
    )
    op.create_index("ix_prime_approvals_user", "pamasmma_execution_approvals", ["user_id", "status", "created_at"])

    for table in ("pamasmma_background_jobs", "pamasmma_agent_runs", "pamasmma_execution_approvals"):
        op.execute(f'ALTER TABLE public."{table}" ENABLE ROW LEVEL SECURITY')


def downgrade() -> None:
    op.drop_table("pamasmma_execution_approvals")
    op.drop_table("pamasmma_agent_runs")
    op.drop_table("pamasmma_background_jobs")
