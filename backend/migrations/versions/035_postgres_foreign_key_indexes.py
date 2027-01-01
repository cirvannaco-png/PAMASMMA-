"""035 — add indexes for foreign keys identified by PostgreSQL advisor.

These indexes keep parent-row deletes/updates and relationship lookups from
scanning child tables as PAMASMMA's durable workspace data grows.
"""
from alembic import op

revision = "035"
down_revision = "034"
branch_labels = None
depends_on = None


_INDEXES = (
    ("ix_pamasmma_jarvis_voice_sessions_conversation_id", "pamasmma_jarvis_voice_sessions", ["conversation_id"]),
    ("ix_pamasmma_jarvis_voice_delegations_conversation_id", "pamasmma_jarvis_voice_delegations", ["conversation_id"]),
    ("ix_pamasmma_image_assets_parent_asset_id", "pamasmma_image_assets", ["parent_asset_id"]),
    ("ix_pamasmma_brand_kits_logo_asset_id", "pamasmma_brand_kits", ["logo_asset_id"]),
    ("ix_pamasmma_execution_approvals_job_id", "pamasmma_execution_approvals", ["job_id"]),
    ("ix_pamasmma_contact_identities_contact_id", "pamasmma_contact_identities", ["contact_id"]),
    ("ix_pamasmma_conversations_contact_id", "pamasmma_conversations", ["contact_id"]),
    ("ix_pamasmma_messages_conversation_id", "pamasmma_messages", ["conversation_id"]),
    ("ix_pamasmma_project_intelligence_depends_on_id", "pamasmma_project_intelligence", ["depends_on_id"]),
    ("ix_pamasmma_project_intelligence_project_id", "pamasmma_project_intelligence", ["project_id"]),
    ("ix_pamasmma_creative_asset_links_project_id", "pamasmma_creative_asset_links", ["project_id"]),
    ("ix_pamasmma_creative_asset_links_social_account_id", "pamasmma_creative_asset_links", ["social_account_id"]),
)


def upgrade() -> None:
    for name, table, columns in _INDEXES:
        op.create_index(name, table, columns, unique=False)


def downgrade() -> None:
    for name, table, _columns in reversed(_INDEXES):
        op.drop_index(name, table_name=table)
