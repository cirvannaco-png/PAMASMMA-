"""020 — Google-only ordinary-user accounts and lifetime login allowance."""
from alembic import op
import sqlalchemy as sa

revision = "020"
down_revision = "019"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.alter_column("pamasmma_users", "username", existing_type=sa.String(100), type_=sa.String(320), existing_nullable=False)
    op.add_column(
        "pamasmma_users",
        sa.Column("google_subject", sa.String(255), nullable=True),
    )
    op.add_column(
        "pamasmma_users",
        sa.Column("google_email", sa.String(320), nullable=True),
    )
    op.add_column(
        "pamasmma_users",
        sa.Column(
            "account_type",
            sa.String(20),
            nullable=False,
            server_default="founder",
        ),
    )
    op.add_column(
        "pamasmma_users",
        sa.Column(
            "successful_login_count",
            sa.Integer(),
            nullable=False,
            server_default="0",
        ),
    )
    op.create_unique_constraint(
        "uq_pamasmma_users_google_subject",
        "pamasmma_users",
        ["google_subject"],
    )
    op.create_check_constraint(
        "ck_pamasmma_users_login_count_nonnegative",
        "pamasmma_users",
        "successful_login_count >= 0",
    )
    op.create_check_constraint(
        "ck_pamasmma_users_account_type",
        "pamasmma_users",
        "account_type IN ('founder', 'ordinary')",
    )


def downgrade() -> None:
    op.alter_column("pamasmma_users", "username", existing_type=sa.String(320), type_=sa.String(100), existing_nullable=False)
    op.drop_constraint("ck_pamasmma_users_account_type", "pamasmma_users", type_="check")
    op.drop_constraint(
        "ck_pamasmma_users_login_count_nonnegative",
        "pamasmma_users",
        type_="check",
    )
    op.drop_constraint(
        "uq_pamasmma_users_google_subject",
        "pamasmma_users",
        type_="unique",
    )
    op.drop_column("pamasmma_users", "successful_login_count")
    op.drop_column("pamasmma_users", "account_type")
    op.drop_column("pamasmma_users", "google_email")
    op.drop_column("pamasmma_users", "google_subject")
