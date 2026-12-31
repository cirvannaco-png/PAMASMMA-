"""021 — safe defaults for legacy authentication flags on ordinary accounts."""
from alembic import op
import sqlalchemy as sa

revision = "021"
down_revision = "020"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # The Google account path uses explicit SQL rather than ORM construction.
    # Server defaults protect any future raw SQL insert as well.
    op.alter_column(
        "pamasmma_users",
        "totp_enabled",
        existing_type=sa.Boolean(),
        existing_nullable=False,
        server_default=sa.false(),
    )
    op.alter_column(
        "pamasmma_users",
        "webauthn_registered",
        existing_type=sa.Boolean(),
        existing_nullable=False,
        server_default=sa.false(),
    )


def downgrade() -> None:
    op.alter_column(
        "pamasmma_users",
        "webauthn_registered",
        existing_type=sa.Boolean(),
        existing_nullable=False,
        server_default=None,
    )
    op.alter_column(
        "pamasmma_users",
        "totp_enabled",
        existing_type=sa.Boolean(),
        existing_nullable=False,
        server_default=None,
    )
