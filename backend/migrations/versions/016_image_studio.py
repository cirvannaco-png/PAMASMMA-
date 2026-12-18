"""Image Studio persistence."""
from alembic import op

revision = "016_image_studio"
down_revision = "015_postgres_runtime_state"
branch_labels = None
depends_on = None


def upgrade():
    op.execute("""
    CREATE TABLE pamasmma_image_brand_kits (
      id uuid PRIMARY KEY DEFAULT gen_random_uuid(), user_id varchar(255) NOT NULL,
      name varchar(120) NOT NULL, palette jsonb NOT NULL DEFAULT '[]'::jsonb,
      typography jsonb NOT NULL DEFAULT '{}'::jsonb, guidelines text NOT NULL DEFAULT '',
      approved boolean NOT NULL DEFAULT false, created_at timestamptz NOT NULL DEFAULT now(),
      UNIQUE(user_id,name)
    );
    CREATE TABLE pamasmma_image_requests (
      id uuid PRIMARY KEY DEFAULT gen_random_uuid(), user_id varchar(255) NOT NULL,
      prompt text NOT NULL, model varchar(120) NOT NULL, source_asset_id uuid NULL, brand_kit_id uuid NULL
        REFERENCES pamasmma_image_brand_kits(id) ON DELETE SET NULL,
      status varchar(24) NOT NULL DEFAULT 'pending_approval',
      approved_at timestamptz NULL, completed_at timestamptz NULL,
      error_code varchar(80) NULL,
      CHECK (status IN ('pending_approval','processing','completed','failed','rejected'))
    );
    CREATE INDEX ix_image_requests_user ON pamasmma_image_requests(user_id);
    CREATE TABLE pamasmma_image_assets (
      id uuid PRIMARY KEY DEFAULT gen_random_uuid(), user_id varchar(255) NOT NULL,
      request_id uuid NULL REFERENCES pamasmma_image_requests(id) ON DELETE SET NULL,
      filename varchar(255) NOT NULL, mime_type varchar(80) NOT NULL,
      content bytea NOT NULL, content_sha256 char(64) NOT NULL,
      parent_asset_id uuid NULL REFERENCES pamasmma_image_assets(id) ON DELETE SET NULL,
      prompt text NOT NULL DEFAULT '', model varchar(120) NOT NULL DEFAULT '',
      created_at timestamptz NOT NULL DEFAULT now()
    );
    CREATE INDEX ix_image_assets_user ON pamasmma_image_assets(user_id,created_at DESC);
    """)


def downgrade():
    op.execute("DROP TABLE IF EXISTS pamasmma_image_assets; DROP TABLE IF EXISTS pamasmma_image_requests; DROP TABLE IF EXISTS pamasmma_image_brand_kits;")
