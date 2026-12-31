"""028 — owner-scoped asynchronous video generation job ledger."""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "028"
down_revision = "027"
branch_labels = None
depends_on = None

def upgrade() -> None:
    op.create_table(
        "pamasmma_media_generation_jobs",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("user_id", sa.String(255), nullable=False),
        sa.Column("provider", sa.String(32), nullable=False),
        sa.Column("model_id", sa.String(160), nullable=False),
        sa.Column("provider_request_id", sa.String(160)),
        sa.Column("prompt", sa.Text(), nullable=False),
        sa.Column("status", sa.String(24), nullable=False, server_default="submitting"),
        sa.Column("input_payload", postgresql.JSONB(), nullable=False, server_default=sa.text("'{}'::jsonb")),
        sa.Column("estimated_cost_usd", sa.Numeric(12,4), nullable=False),
        sa.Column("approved_max_cost_usd", sa.Numeric(12,4), nullable=False),
        sa.Column("idempotency_key", sa.String(160)),
        sa.Column("output_url", sa.Text()),
        sa.Column("output_object_key", sa.String(512)),
        sa.Column("error_code", sa.String(80)),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("completed_at", sa.DateTime(timezone=True)),
        sa.CheckConstraint("provider='fal'", name="ck_pamasmma_media_job_provider"),
        sa.CheckConstraint("status IN ('submitting','queued','in_progress','completed','failed')", name="ck_pamasmma_media_job_status"),
        sa.CheckConstraint("estimated_cost_usd >= 0 AND approved_max_cost_usd >= estimated_cost_usd", name="ck_pamasmma_media_job_cost_ceiling"),
        sa.UniqueConstraint("user_id","idempotency_key",name="uq_pamasmma_media_job_idempotency"),
    )
    op.create_index("ix_pamasmma_media_jobs_user_created","pamasmma_media_generation_jobs",["user_id","created_at"])
    op.create_index("ix_pamasmma_media_jobs_provider_request","pamasmma_media_generation_jobs",["provider","provider_request_id"])
    op.execute('ALTER TABLE public."pamasmma_media_generation_jobs" ENABLE ROW LEVEL SECURITY')

def downgrade() -> None:
    op.drop_index("ix_pamasmma_media_jobs_provider_request",table_name="pamasmma_media_generation_jobs")
    op.drop_index("ix_pamasmma_media_jobs_user_created",table_name="pamasmma_media_generation_jobs")
    op.drop_table("pamasmma_media_generation_jobs")
