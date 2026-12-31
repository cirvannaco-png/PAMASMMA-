"""031 — MCP health telemetry and normalized health snapshots."""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "031"
down_revision = "030"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("pamasmma_mcp_connectors", sa.Column("last_health_status", sa.String(40)))
    op.add_column("pamasmma_mcp_connectors", sa.Column("last_health_checked_at", sa.DateTime(timezone=True)))
    op.add_column("pamasmma_mcp_connectors", sa.Column("last_latency_ms", sa.Integer()))
    op.add_column("pamasmma_mcp_connectors", sa.Column("last_error_category", sa.String(80)))
    op.add_column("pamasmma_mcp_connectors", sa.Column("last_error_message", sa.String(1000)))
    op.add_column("pamasmma_mcp_connectors", sa.Column("last_transport", sa.String(40)))
    op.add_column("pamasmma_mcp_connectors", sa.Column("last_tool_count", sa.Integer()))
    op.add_column(
        "pamasmma_mcp_connectors",
        sa.Column("consecutive_failures", sa.Integer(), nullable=False, server_default="0"),
    )
    op.add_column("pamasmma_mcp_connectors", sa.Column("oauth_token_expires_at", sa.DateTime(timezone=True)))

    op.create_table(
        "pamasmma_health_snapshots",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("user_id", sa.String(255), nullable=False),
        sa.Column("source", sa.String(40), nullable=False),
        sa.Column("metric_type", sa.String(100), nullable=False),
        sa.Column("value", sa.Numeric(20, 6), nullable=False),
        sa.Column("unit", sa.String(40), nullable=False),
        sa.Column("window_start", sa.DateTime(timezone=True), nullable=False),
        sa.Column("window_end", sa.DateTime(timezone=True), nullable=False),
        sa.Column("source_app", sa.String(255)),
        sa.Column("device_label", sa.String(255)),
        sa.Column("synced_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.UniqueConstraint(
            "user_id", "source", "metric_type", "window_start", "window_end",
            name="uq_pamasmma_health_snapshot_window",
        ),
        sa.CheckConstraint(
            "source IN ('google_health_api', 'android_health_connect')",
            name="ck_pamasmma_health_snapshot_source",
        ),
        sa.CheckConstraint("window_end >= window_start", name="ck_pamasmma_health_snapshot_window"),
    )
    op.create_index(
        "ix_pamasmma_health_snapshots_user_window",
        "pamasmma_health_snapshots",
        ["user_id", "window_end"],
    )
    op.execute('ALTER TABLE public."pamasmma_health_snapshots" ENABLE ROW LEVEL SECURITY')


def downgrade() -> None:
    op.drop_index("ix_pamasmma_health_snapshots_user_window", table_name="pamasmma_health_snapshots")
    op.drop_table("pamasmma_health_snapshots")
    op.drop_column("pamasmma_mcp_connectors", "oauth_token_expires_at")
    op.drop_column("pamasmma_mcp_connectors", "consecutive_failures")
    op.drop_column("pamasmma_mcp_connectors", "last_tool_count")
    op.drop_column("pamasmma_mcp_connectors", "last_transport")
    op.drop_column("pamasmma_mcp_connectors", "last_error_message")
    op.drop_column("pamasmma_mcp_connectors", "last_error_category")
    op.drop_column("pamasmma_mcp_connectors", "last_latency_ms")
    op.drop_column("pamasmma_mcp_connectors", "last_health_checked_at")
    op.drop_column("pamasmma_mcp_connectors", "last_health_status")
