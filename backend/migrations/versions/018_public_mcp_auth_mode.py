"""018 — explicit unauthenticated public MCP connector mode."""
from alembic import op

revision = "018"
down_revision = "017"
branch_labels = None
depends_on = None


def upgrade() -> None:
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
    op.execute(
        "UPDATE pamasmma_mcp_connectors SET auth_status='public' "
        "WHERE auth_mode='none' AND enabled=true"
    )


def downgrade() -> None:
    op.execute(
        "UPDATE pamasmma_mcp_connectors SET auth_mode='bearer', auth_status='configured' "
        "WHERE auth_mode='none'"
    )
    op.drop_constraint(
        "ck_pamasmma_mcp_auth_mode",
        "pamasmma_mcp_connectors",
        type_="check",
    )
    op.create_check_constraint(
        "ck_pamasmma_mcp_auth_mode",
        "pamasmma_mcp_connectors",
        "auth_mode IN ('bearer', 'oauth')",
    )
