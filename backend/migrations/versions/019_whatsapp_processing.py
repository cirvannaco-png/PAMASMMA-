"""019 — durable WhatsApp processing leases and outbound reply state."""
from alembic import op
import sqlalchemy as sa

revision = "019"
down_revision = "018"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "pamasmma_whatsapp_inbox",
        sa.Column("lease_expires_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.add_column(
        "pamasmma_whatsapp_inbox",
        sa.Column("next_attempt_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.add_column(
        "pamasmma_whatsapp_inbox",
        sa.Column("reply_text", sa.Text(), nullable=True),
    )
    op.add_column(
        "pamasmma_whatsapp_inbox",
        sa.Column("outbound_message_id", sa.String(255), nullable=True),
    )
    op.drop_constraint(
        "ck_pamasmma_whatsapp_inbox_status",
        "pamasmma_whatsapp_inbox",
        type_="check",
    )
    op.create_check_constraint(
        "ck_pamasmma_whatsapp_inbox_status",
        "pamasmma_whatsapp_inbox",
        "status IN ('queued', 'processing', 'reply_ready', 'sending', 'processed', 'failed')",
    )
    op.create_index(
        "ix_pamasmma_whatsapp_inbox_due",
        "pamasmma_whatsapp_inbox",
        ["status", "next_attempt_at", "lease_expires_at"],
    )


def downgrade() -> None:
    op.drop_index("ix_pamasmma_whatsapp_inbox_due", table_name="pamasmma_whatsapp_inbox")
    op.drop_constraint(
        "ck_pamasmma_whatsapp_inbox_status",
        "pamasmma_whatsapp_inbox",
        type_="check",
    )
    op.execute(
        """
        UPDATE pamasmma_whatsapp_inbox
        SET status = CASE
            WHEN status = 'reply_ready' THEN 'queued'
            WHEN status = 'sending' THEN 'failed'
            ELSE status
        END
        WHERE status IN ('reply_ready', 'sending')
        """
    )
    op.create_check_constraint(
        "ck_pamasmma_whatsapp_inbox_status",
        "pamasmma_whatsapp_inbox",
        "status IN ('queued', 'processing', 'processed', 'failed')",
    )
    op.drop_column("pamasmma_whatsapp_inbox", "outbound_message_id")
    op.drop_column("pamasmma_whatsapp_inbox", "reply_text")
    op.drop_column("pamasmma_whatsapp_inbox", "next_attempt_at")
    op.drop_column("pamasmma_whatsapp_inbox", "lease_expires_at")
