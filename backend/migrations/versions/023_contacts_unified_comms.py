"""023 — normalized contacts, identities and unified communications inbox."""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "023"
down_revision = "022"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "pamasmma_contacts",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("user_id", sa.String(255), nullable=False),
        sa.Column("display_name", sa.String(180), nullable=False),
        sa.Column("email", sa.String(320), nullable=True),
        sa.Column("phone", sa.String(40), nullable=True),
        sa.Column("organization", sa.String(180), nullable=True),
        sa.Column("notes", sa.Text(), nullable=False, server_default=""),
        sa.Column("tags", postgresql.JSONB(), nullable=False, server_default=sa.text("'[]'::jsonb")),
        sa.Column("metadata", postgresql.JSONB(), nullable=False, server_default=sa.text("'{}'::jsonb")),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("archived_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index("ix_prime_contacts_user_name", "pamasmma_contacts", ["user_id", "display_name"])
    op.create_index("ix_prime_contacts_user_updated", "pamasmma_contacts", ["user_id", "updated_at"])

    op.create_table(
        "pamasmma_contact_identities",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("user_id", sa.String(255), nullable=False),
        sa.Column("contact_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("pamasmma_contacts.id", ondelete="CASCADE"), nullable=False),
        sa.Column("provider", sa.String(40), nullable=False),
        sa.Column("external_id", sa.String(255), nullable=False),
        sa.Column("display_handle", sa.String(255), nullable=True),
        sa.Column("metadata", postgresql.JSONB(), nullable=False, server_default=sa.text("'{}'::jsonb")),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.UniqueConstraint("user_id", "provider", "external_id", name="uq_prime_contact_identity"),
    )
    op.create_index("ix_prime_contact_identity_contact", "pamasmma_contact_identities", ["user_id", "contact_id"])

    op.create_table(
        "pamasmma_conversations",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("user_id", sa.String(255), nullable=False),
        sa.Column("contact_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("pamasmma_contacts.id", ondelete="SET NULL"), nullable=True),
        sa.Column("provider", sa.String(40), nullable=False),
        sa.Column("external_conversation_id", sa.String(255), nullable=False),
        sa.Column("title", sa.String(255), nullable=False, server_default=""),
        sa.Column("status", sa.String(20), nullable=False, server_default="open"),
        sa.Column("unread_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("last_message_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("metadata", postgresql.JSONB(), nullable=False, server_default=sa.text("'{}'::jsonb")),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.UniqueConstraint("user_id", "provider", "external_conversation_id", name="uq_prime_conversation_provider_id"),
        sa.CheckConstraint("status IN ('open','archived','snoozed')", name="ck_prime_conversation_status"),
        sa.CheckConstraint("unread_count >= 0", name="ck_prime_conversation_unread"),
    )
    op.create_index("ix_prime_conversations_inbox", "pamasmma_conversations", ["user_id", "status", "last_message_at"])

    op.create_table(
        "pamasmma_messages",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("user_id", sa.String(255), nullable=False),
        sa.Column("conversation_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("pamasmma_conversations.id", ondelete="CASCADE"), nullable=False),
        sa.Column("provider_message_id", sa.String(255), nullable=True),
        sa.Column("direction", sa.String(12), nullable=False),
        sa.Column("message_type", sa.String(32), nullable=False, server_default="text"),
        sa.Column("body", sa.Text(), nullable=False, server_default=""),
        sa.Column("attachments", postgresql.JSONB(), nullable=False, server_default=sa.text("'[]'::jsonb")),
        sa.Column("delivery_status", sa.String(20), nullable=False, server_default="received"),
        sa.Column("metadata", postgresql.JSONB(), nullable=False, server_default=sa.text("'{}'::jsonb")),
        sa.Column("sent_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.UniqueConstraint("user_id", "conversation_id", "provider_message_id", name="uq_prime_provider_message"),
        sa.CheckConstraint("direction IN ('inbound','outbound')", name="ck_prime_message_direction"),
        sa.CheckConstraint("delivery_status IN ('received','draft','queued','sent','delivered','read','failed')", name="ck_prime_message_delivery"),
    )
    op.create_index("ix_prime_messages_conversation", "pamasmma_messages", ["user_id", "conversation_id", "created_at"])

    for table in ("pamasmma_contacts", "pamasmma_contact_identities", "pamasmma_conversations", "pamasmma_messages"):
        op.execute(f'ALTER TABLE public."{table}" ENABLE ROW LEVEL SECURITY')


def downgrade() -> None:
    op.drop_table("pamasmma_messages")
    op.drop_table("pamasmma_conversations")
    op.drop_table("pamasmma_contact_identities")
    op.drop_table("pamasmma_contacts")
