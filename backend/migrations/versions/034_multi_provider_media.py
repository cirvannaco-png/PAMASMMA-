"""034 — permit governed hosted media composition providers."""
from alembic import op

revision = "034"
down_revision = "033"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.drop_constraint(
        "ck_pamasmma_media_job_provider",
        "pamasmma_media_generation_jobs",
        type_="check",
    )
    op.create_check_constraint(
        "ck_pamasmma_media_job_provider",
        "pamasmma_media_generation_jobs",
        "provider IN ('fal','json2video','shotstack','creatomate')",
    )


def downgrade() -> None:
    op.drop_constraint(
        "ck_pamasmma_media_job_provider",
        "pamasmma_media_generation_jobs",
        type_="check",
    )
    op.create_check_constraint(
        "ck_pamasmma_media_job_provider",
        "pamasmma_media_generation_jobs",
        "provider='fal'",
    )
