"""017 — durable Image Studio assets, brand kits and approvals."""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "017"
down_revision = "016"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "pamasmma_image_assets",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("user_id", sa.String(255), nullable=False, index=True),
        sa.Column("filename", sa.String(255), nullable=False),
        sa.Column("mime_type", sa.String(32), nullable=False),
        sa.Column("size_bytes", sa.BigInteger(), nullable=False),
        sa.Column("content_hash", sa.String(64), nullable=False),
        sa.Column("content", sa.LargeBinary(), nullable=False),
        sa.Column("provider", sa.String(32), nullable=False, server_default="upload"),
        sa.Column("model", sa.String(128), nullable=True),
        sa.Column("generation_metadata", postgresql.JSONB(), nullable=False, server_default=sa.text("'{}'::jsonb")),
        sa.Column("prompt", sa.Text(), nullable=False, server_default=""),
        sa.Column("parent_asset_id", postgresql.UUID(as_uuid=True),
                  sa.ForeignKey("pamasmma_image_assets.id", ondelete="SET NULL"), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.CheckConstraint("size_bytes > 0 AND size_bytes <= 8388608", name="ck_pamasmma_image_asset_size"),
    )
    op.create_index("ix_pamasmma_image_assets_user_created", "pamasmma_image_assets", ["user_id", "created_at"])
    op.create_index("ix_pamasmma_image_assets_user_hash", "pamasmma_image_assets", ["user_id", "content_hash"])

    op.create_table(
        "pamasmma_brand_kits",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("user_id", sa.String(255), nullable=False, index=True),
        sa.Column("name", sa.String(120), nullable=False),
        sa.Column("colors", postgresql.JSONB(), nullable=False, server_default=sa.text("'[]'::jsonb")),
        sa.Column("typography", postgresql.JSONB(), nullable=False, server_default=sa.text("'{}'::jsonb")),
        sa.Column("guidelines", sa.Text(), nullable=False, server_default=""),
        sa.Column("logo_asset_id", postgresql.UUID(as_uuid=True),
                  sa.ForeignKey("pamasmma_image_assets.id", ondelete="SET NULL"), nullable=True),
        sa.Column("version", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
    )
    op.create_index("ix_pamasmma_brand_kits_user_updated", "pamasmma_brand_kits", ["user_id", "updated_at"])
    op.create_table(
        "pamasmma_brand_kit_revisions",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("brand_kit_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("pamasmma_brand_kits.id", ondelete="CASCADE"), nullable=False),
        sa.Column("user_id", sa.String(255), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("snapshot", postgresql.JSONB(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.UniqueConstraint("brand_kit_id", "version", name="uq_pamasmma_brand_kit_revision"),
    )
    op.create_index("ix_pamasmma_brand_kit_revisions_user", "pamasmma_brand_kit_revisions", ["user_id", "brand_kit_id", "version"])

    op.create_table(
        "pamasmma_image_approvals",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("user_id", sa.String(255), nullable=False, index=True),
        sa.Column("action", sa.String(32), nullable=False),
        sa.Column("purpose", sa.String(500), nullable=False),
        sa.Column("estimated_cost", sa.Numeric(12, 2), nullable=False, server_default="0"),
        sa.Column("currency", sa.String(3), nullable=False, server_default="USD"),
        sa.Column("status", sa.String(16), nullable=False, server_default="pending"),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("metadata", postgresql.JSONB(), nullable=False, server_default=sa.text("'{}'::jsonb")),
        sa.Column("decided_by", sa.String(255), nullable=True),
        sa.Column("decided_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("consumed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.CheckConstraint("action IN ('paid_generation','external_upload','schedule','publish')", name="ck_pamasmma_image_approval_action"),
        sa.CheckConstraint("status IN ('pending','approved','rejected','expired','consumed')", name="ck_pamasmma_image_approval_status"),
        sa.CheckConstraint("estimated_cost >= 0", name="ck_pamasmma_image_approval_cost"),
    )
    op.create_index("ix_pamasmma_image_approvals_user_created", "pamasmma_image_approvals", ["user_id", "created_at"])

    # Migration 016 hardens existing tables, but its RLS enablement is not
    # inherited by tables created later. Apply the same boundary to every
    # Image Studio table before the application starts using them.
    table_names = (
        "pamasmma_image_assets",
        "pamasmma_brand_kits",
        "pamasmma_brand_kit_revisions",
        "pamasmma_image_approvals",
    )
    for table_name in table_names:
        op.execute(f'ALTER TABLE public."{table_name}" ENABLE ROW LEVEL SECURITY')

    op.execute(
        """
        DO $
        DECLARE
            table_name text;
            has_api_roles boolean;
        BEGIN
            SELECT count(*) = 2
              INTO has_api_roles
              FROM pg_roles
             WHERE rolname IN ('anon', 'authenticated');

            IF has_api_roles THEN
                FOREACH table_name IN ARRAY ARRAY[
                    'pamasmma_image_assets',
                    'pamasmma_brand_kits',
                    'pamasmma_brand_kit_revisions',
                    'pamasmma_image_approvals'
                ]
                LOOP
                    EXECUTE format(
                        'REVOKE ALL PRIVILEGES ON TABLE public.%I FROM anon, authenticated',
                        table_name
                    );
                END LOOP;
            END IF;
        END
        $;
        """
    )


def downgrade() -> None:
    op.drop_index("ix_pamasmma_image_approvals_user_created", table_name="pamasmma_image_approvals")
    op.drop_table("pamasmma_image_approvals")
    op.drop_index("ix_pamasmma_brand_kit_revisions_user", table_name="pamasmma_brand_kit_revisions")
    op.drop_table("pamasmma_brand_kit_revisions")
    op.drop_index("ix_pamasmma_brand_kits_user_updated", table_name="pamasmma_brand_kits")
    op.drop_table("pamasmma_brand_kits")
    op.drop_index("ix_pamasmma_image_assets_user_hash", table_name="pamasmma_image_assets")
    op.drop_index("ix_pamasmma_image_assets_user_created", table_name="pamasmma_image_assets")
    op.drop_table("pamasmma_image_assets")
