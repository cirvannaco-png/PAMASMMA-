"""023 — project intelligence, portable offline mutations, contacts and unified inbox."""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "023"
down_revision = "022"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "pamasmma_project_intelligence",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("project_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("pamasmma_projects.id", ondelete="CASCADE"), nullable=False),
        sa.Column("user_id", sa.String(255), nullable=False),
        sa.Column("kind", sa.String(20), nullable=False),
        sa.Column("title", sa.String(180), nullable=False),
        sa.Column("description", sa.Text(), nullable=False, server_default=""),
        sa.Column("status", sa.String(24), nullable=False, server_default="open"),
        sa.Column("amount", sa.Numeric(14, 2), nullable=True),
        sa.Column("currency", sa.String(3), nullable=True),
        sa.Column("target_date", sa.DateTime(timezone=True), nullable=True),
        sa.Column("depends_on_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("pamasmma_project_intelligence.id", ondelete="SET NULL"), nullable=True),
        sa.Column("metadata", postgresql.JSONB(), nullable=False, server_default=sa.text("'{}'::jsonb")),
        sa.Column("version", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.CheckConstraint("kind IN ('goal','milestone','budget','decision','risk','dependency')", name="ck_prime_intel_kind"),
        sa.CheckConstraint("version >= 1", name="ck_prime_intel_version"),
    )
    op.create_index("ix_prime_intel_project", "pamasmma_project_intelligence", ["user_id", "project_id", "kind", "updated_at"])

    op.create_table(
        "pamasmma_contacts",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("user_id", sa.String(255), nullable=False),
        sa.Column("display_name", sa.String(180), nullable=False),
        sa.Column("email", sa.String(320), nullable=True),
        sa.Column("phone", sa.String(40), nullable=True),
        sa.Column("organisation", sa.String(180), nullable=True),
        sa.Column("notes", sa.Text(), nullable=False, server_default=""),
        sa.Column("metadata", postgresql.JSONB(), nullable=False, server_default=sa.text("'{}'::jsonb")),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
    )
    op.create_index("ix_prime_contacts_user_name", "pamasmma_contacts", ["user_id", "display_name"])

    op.create_table(
        "pamasmma_communications",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("user_id", sa.String(255), nullable=False),
        sa.Column("contact_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("pamasmma_contacts.id", ondelete="SET NULL"), nullable=True),
        sa.Column("provider", sa.String(40), nullable=False),
        sa.Column("external_thread_id", sa.String(255), nullable=True),
        sa.Column("external_message_id", sa.String(255), nullable=False),
        sa.Column("direction", sa.String(12), nullable=False),
        sa.Column("subject", sa.String(500), nullable=True),
        sa.Column("body", sa.Text(), nullable=False, server_default=""),
        sa.Column("status", sa.String(24), nullable=False, server_default="received"),
        sa.Column("received_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("metadata", postgresql.JSONB(), nullable=False, server_default=sa.text("'{}'::jsonb")),
        sa.CheckConstraint("direction IN ('inbound','outbound')", name="ck_prime_comm_direction"),
        sa.UniqueConstraint("user_id", "provider", "external_message_id", name="uq_prime_comm_external_message"),
    )
    op.create_index("ix_prime_comms_inbox", "pamasmma_communications", ["user_id", "received_at"])

    op.create_table(
        "pamasmma_offline_mutations",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("user_id", sa.String(255), nullable=False),
        sa.Column("idempotency_key", sa.String(160), nullable=False),
        sa.Column("entity_type", sa.String(40), nullable=False),
        sa.Column("entity_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("operation", sa.String(12), nullable=False),
        sa.Column("base_version", sa.Integer(), nullable=False),
        sa.Column("payload", postgresql.JSONB(), nullable=False, server_default=sa.text("'{}'::jsonb")),
        sa.Column("status", sa.String(16), nullable=False, server_default="queued"),
        sa.Column("result", postgresql.JSONB(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("applied_at", sa.DateTime(timezone=True), nullable=True),
        sa.UniqueConstraint("user_id", "idempotency_key", name="uq_prime_offline_idempotency"),
        sa.CheckConstraint("operation IN ('create','update','delete')", name="ck_prime_offline_operation"),
        sa.CheckConstraint("status IN ('queued','applied','conflict','rejected')", name="ck_prime_offline_status"),
    )
    op.create_index("ix_prime_offline_user_status", "pamasmma_offline_mutations", ["user_id", "status", "created_at"])

    for table in ("pamasmma_project_intelligence", "pamasmma_contacts", "pamasmma_communications", "pamasmma_offline_mutations"):
        op.execute(f'ALTER TABLE public."{table}" ENABLE ROW LEVEL SECURITY')


def downgrade() -> None:
    op.drop_table("pamasmma_offline_mutations")
    op.drop_table("pamasmma_communications")
    op.drop_table("pamasmma_contacts")
    op.drop_table("pamasmma_project_intelligence")
