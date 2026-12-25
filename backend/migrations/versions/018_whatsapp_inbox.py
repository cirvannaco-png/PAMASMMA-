"""018 — durable, idempotent WhatsApp inbound message inbox."""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "018"
down_revision = "017"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "pamasmma_whatsapp_inbox",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("provider_message_id", sa.String(255), nullable=False, unique=True),
        sa.Column("phone_number_id", sa.String(64), nullable=False, server_default=""),
        sa.Column("sender_wa_id", sa.String(64), nullable=False),
        sa.Column("message_type", sa.String(32), nullable=False, server_default="unknown"),
        sa.Column("provider_timestamp", sa.String(32), nullable=False, server_default=""),
        sa.Column("message_payload", postgresql.JSONB(), nullable=False),
        sa.Column("status", sa.String(20), nullable=False, server_default="queued"),
        sa.Column("attempts", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("last_error", sa.Text(), nullable=True),
        sa.Column("received_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("processed_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint(
            "status IN ('queued', 'processing', 'processed', 'failed')",
            name="ck_pamasmma_whatsapp_inbox_status",
        ),
        sa.CheckConstraint("attempts >= 0", name="ck_pamasmma_whatsapp_inbox_attempts"),
    )
    op.create_index(
        "ix_pamasmma_whatsapp_inbox_queue",
        "pamasmma_whatsapp_inbox",
        ["status", "received_at"],
    )
    op.execute('ALTER TABLE public."pamasmma_whatsapp_inbox" ENABLE ROW LEVEL SECURITY')
    op.create_index(
        "ix_pamasmma_whatsapp_inbox_sender",
        "pamasmma_whatsapp_inbox",
        ["sender_wa_id", "received_at"],
    )


def downgrade() -> None:
    op.drop_index("ix_pamasmma_whatsapp_inbox_sender", table_name="pamasmma_whatsapp_inbox")
    op.drop_index("ix_pamasmma_whatsapp_inbox_queue", table_name="pamasmma_whatsapp_inbox")
    op.drop_table("pamasmma_whatsapp_inbox")
