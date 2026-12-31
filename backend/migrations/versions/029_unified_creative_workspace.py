"""029 — connect generated media to projects and social workspaces."""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "029"
down_revision = "028"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "pamasmma_creative_asset_links",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("user_id", sa.String(255), nullable=False),
        sa.Column("source_type", sa.String(16), nullable=False),
        sa.Column("source_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("project_id", postgresql.UUID(as_uuid=True),
                  sa.ForeignKey("pamasmma_projects.id", ondelete="CASCADE")),
        sa.Column("social_account_id", postgresql.UUID(as_uuid=True),
                  sa.ForeignKey("pamasmma_social_accounts.id", ondelete="CASCADE")),
        sa.Column("campaign_name", sa.String(160)),
        sa.Column("role", sa.String(32), nullable=False, server_default="draft"),
        sa.Column("brief", sa.Text(), nullable=False, server_default=""),
        sa.Column("metadata", postgresql.JSONB(), nullable=False,
                  server_default=sa.text("'{}'::jsonb")),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False,
                  server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False,
                  server_default=sa.func.now()),
        sa.CheckConstraint("source_type IN ('image','video')",
                           name="ck_creative_asset_link_source_type"),
        sa.CheckConstraint("role IN ('concept','draft','approved','scheduled','published','archive')",
                           name="ck_creative_asset_link_role"),
        sa.CheckConstraint(
            "project_id IS NOT NULL OR social_account_id IS NOT NULL OR campaign_name IS NOT NULL",
            name="ck_creative_asset_link_has_context",
        ),
    )
    op.create_index(
        "ix_creative_asset_links_user_updated",
        "pamasmma_creative_asset_links", ["user_id", "updated_at"],
    )
    op.create_index(
        "ix_creative_asset_links_source",
        "pamasmma_creative_asset_links", ["user_id", "source_type", "source_id"],
    )
    op.create_index(
        "ix_creative_asset_links_project",
        "pamasmma_creative_asset_links", ["user_id", "project_id"],
    )
    op.create_index(
        "ix_creative_asset_links_social",
        "pamasmma_creative_asset_links", ["user_id", "social_account_id"],
    )
    op.execute('ALTER TABLE public."pamasmma_creative_asset_links" ENABLE ROW LEVEL SECURITY')


def downgrade() -> None:
    op.drop_index("ix_creative_asset_links_social", table_name="pamasmma_creative_asset_links")
    op.drop_index("ix_creative_asset_links_project", table_name="pamasmma_creative_asset_links")
    op.drop_index("ix_creative_asset_links_source", table_name="pamasmma_creative_asset_links")
    op.drop_index("ix_creative_asset_links_user_updated", table_name="pamasmma_creative_asset_links")
    op.drop_table("pamasmma_creative_asset_links")
