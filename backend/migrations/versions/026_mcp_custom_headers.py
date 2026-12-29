"""026 — encrypted custom HTTP headers for provider-specific MCP authentication."""
from alembic import op
import sqlalchemy as sa

revision = "026"
down_revision = "025"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "pamasmma_mcp_connectors",
        sa.Column("custom_headers_enc", sa.Text(), nullable=True),
    )
    op.drop_constraint(
        "ck_pamasmma_mcp_auth_mode",
        "pamasmma_mcp_connectors",
        type_="check",
    )
    op.create_check_constraint(
        "ck_pamasmma_mcp_auth_mode",
        "pamasmma_mcp_connectors",
        "auth_mode IN ('none', 'bearer', 'oauth', 'custom_headers')",
    )


def downgrade() -> None:
    bind = op.get_bind()
    configured = bind.scalar(
        sa.text(
            "SELECT count(*) FROM pamasmma_mcp_connectors "
            "WHERE auth_mode='custom_headers'"
        )
    )
    if configured:
        raise RuntimeError(
            "Cannot downgrade MCP custom-header authentication while connectors use it."
        )
    op.drop_constraint(
        "ck_pamasmma_mcp_auth_mode",
        "pamasmma_mcp_connectors",
        type_="check",
    )
    op.create_check_constraint(
        "ck_pamasmma_mcp_auth_mode",
        "pamasmma_mcp_connectors",
        "auth_mode IN ('none', 'bearer', 'oauth')",
    )
    op.drop_column("pamasmma_mcp_connectors", "custom_headers_enc")
