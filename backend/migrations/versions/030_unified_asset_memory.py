"""030 — unified owner-scoped registry for uploaded and generated assets."""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "030"
down_revision = "029"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "pamasmma_asset_memory",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("user_id", sa.String(255), nullable=False),
        sa.Column("source_type", sa.String(24), nullable=False),
        sa.Column("source_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("filename", sa.String(255), nullable=False),
        sa.Column("media_type", sa.String(127), nullable=False),
        sa.Column("size_bytes", sa.BigInteger()),
        sa.Column("content_hash", sa.String(64)),
        sa.Column("storage_key", sa.Text()),
        sa.Column("content", sa.LargeBinary()),
        sa.Column("storage_state", sa.String(24), nullable=False, server_default="metadata_only"),
        sa.Column("prompt", sa.Text(), nullable=False, server_default=""),
        sa.Column("metadata", postgresql.JSONB(), nullable=False,
                  server_default=sa.text("'{}'::jsonb")),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False,
                  server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False,
                  server_default=sa.func.now()),
        sa.UniqueConstraint("user_id", "source_type", "source_id",
                            name="uq_asset_memory_owner_source"),
        sa.CheckConstraint("source_type IN ('image','video','knowledge')",
                           name="ck_asset_memory_source_type"),
        sa.CheckConstraint("storage_state IN ('r2','database','provider_ephemeral','metadata_only')",
                           name="ck_asset_memory_storage_state"),
    )
    op.create_index("ix_asset_memory_user_created", "pamasmma_asset_memory",
                    ["user_id", "created_at"])
    op.create_index("ix_asset_memory_user_type_created", "pamasmma_asset_memory",
                    ["user_id", "source_type", "created_at"])
    op.execute('ALTER TABLE public."pamasmma_asset_memory" ENABLE ROW LEVEL SECURITY')

    op.execute("""
        INSERT INTO pamasmma_asset_memory
            (id,user_id,source_type,source_id,filename,media_type,size_bytes,
             content_hash,storage_key,storage_state,prompt,metadata,created_at,updated_at)
        SELECT gen_random_uuid(),user_id,'image',id,filename,mime_type,size_bytes,
               content_hash,object_key,
               CASE WHEN object_key IS NOT NULL THEN 'r2' ELSE 'database' END,
               COALESCE(prompt,''),COALESCE(generation_metadata,'{}'::jsonb),
               created_at,NOW()
        FROM pamasmma_image_assets
        ON CONFLICT (user_id,source_type,source_id) DO NOTHING
    """)
    op.execute("""
        INSERT INTO pamasmma_asset_memory
            (id,user_id,source_type,source_id,filename,media_type,size_bytes,
             storage_key,storage_state,prompt,metadata,created_at,updated_at)
        SELECT gen_random_uuid(),user_id,'video',id,
               'generated-video-' || id::text || '.mp4','video/mp4',NULL,
               output_object_key,
               CASE WHEN output_object_key IS NOT NULL THEN 'r2'
                    WHEN output_url IS NOT NULL THEN 'provider_ephemeral'
                    ELSE 'metadata_only' END,
               COALESCE(prompt,''),jsonb_build_object('model_id',model_id,'status',status),
               created_at,NOW()
        FROM pamasmma_media_generation_jobs
        WHERE status='completed'
        ON CONFLICT (user_id,source_type,source_id) DO NOTHING
    """)
    op.execute("""
        INSERT INTO pamasmma_asset_memory
            (id,user_id,source_type,source_id,filename,media_type,size_bytes,
             content_hash,storage_key,storage_state,prompt,metadata,created_at,updated_at)
        SELECT gen_random_uuid(),user_id,'knowledge',id,filename,
               COALESCE((metadata::jsonb)->>'content_type',media_type,'application/octet-stream'),
               size_bytes,content_hash,(metadata::jsonb)->>'object_key',
               CASE WHEN (metadata::jsonb)->>'object_key' IS NOT NULL THEN 'r2'
                    ELSE 'metadata_only' END,
               '',COALESCE(metadata::jsonb,'{}'::jsonb),created_at,NOW()
        FROM pamasmma_knowledge_sources
        ON CONFLICT (user_id,source_type,source_id) DO NOTHING
    """)


def downgrade() -> None:
    op.drop_index("ix_asset_memory_user_type_created", table_name="pamasmma_asset_memory")
    op.drop_index("ix_asset_memory_user_created", table_name="pamasmma_asset_memory")
    op.drop_table("pamasmma_asset_memory")
