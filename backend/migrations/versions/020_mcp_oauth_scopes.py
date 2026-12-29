"""020 persist requested MCP OAuth scopes per connector."""
from alembic import op
import sqlalchemy as sa

revision = "020"
down_revision = "019"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "pamasmma_mcp_connectors",
        sa.Column("oauth_scopes", sa.Text(), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("pamasmma_mcp_connectors", "oauth_scopes")
