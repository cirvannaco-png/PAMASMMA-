"""015 — PostgreSQL-backed TTL state, rate limits and delivery idempotency."""
from alembic import op
import sqlalchemy as sa

revision = "015"
down_revision = "014"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "pamasmma_runtime_state",
        sa.Column("namespace", sa.String(64), nullable=False),
        sa.Column("state_key", sa.String(512), nullable=False),
        sa.Column("value", sa.Text(), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.PrimaryKeyConstraint("namespace", "state_key", name="pk_pamasmma_runtime_state"),
    )
    op.create_index(
        "ix_pamasmma_runtime_state_expiry",
        "pamasmma_runtime_state",
        ["expires_at"],
        postgresql_where=sa.text("expires_at IS NOT NULL"),
    )


def downgrade() -> None:
    op.drop_index("ix_pamasmma_runtime_state_expiry", table_name="pamasmma_runtime_state")
    op.drop_table("pamasmma_runtime_state")
