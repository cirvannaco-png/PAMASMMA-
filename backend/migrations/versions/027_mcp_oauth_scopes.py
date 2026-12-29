"""027 — persist requested OAuth scopes per MCP connector."""
from alembic import op
import sqlalchemy as sa

revision = "027"
down_revision = "026"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "pamasmma_mcp_connectors",
        sa.Column("oauth_scopes", sa.Text(), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("pamasmma_mcp_connectors", "oauth_scopes")
