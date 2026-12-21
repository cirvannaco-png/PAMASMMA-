"""016 — Harden Supabase public-schema application table access.

The application accesses its tables through the trusted FastAPI service using
the database owner connection. Browser clients do not use Supabase Data API.
Keep that boundary explicit: anon/authenticated must not access application
tables directly, and RLS remains enabled as defense in depth.
"""
from alembic import op

revision = "016"
down_revision = "015"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        """
        DO $$
        DECLARE
            item record;
            has_api_roles boolean;
        BEGIN
            SELECT count(*) = 2
              INTO has_api_roles
              FROM pg_roles
             WHERE rolname IN ('anon', 'authenticated');

            FOR item IN
                SELECT schemaname, tablename
                  FROM pg_tables
                 WHERE schemaname = 'public'
                   AND (left(tablename, 9) = 'pamasmma_' OR tablename = 'alembic_version')
            LOOP
                EXECUTE format(
                    'ALTER TABLE %I.%I ENABLE ROW LEVEL SECURITY',
                    item.schemaname,
                    item.tablename
                );

                IF has_api_roles THEN
                    EXECUTE format(
                        'REVOKE ALL PRIVILEGES ON TABLE %I.%I FROM anon, authenticated',
                        item.schemaname,
                        item.tablename
                    );
                END IF;
            END LOOP;

            IF has_api_roles THEN
                FOR item IN
                    SELECT sequence_schema, sequence_name
                      FROM information_schema.sequences
                     WHERE sequence_schema = 'public'
                       AND left(sequence_name, 9) = 'pamasmma_'
                LOOP
                    EXECUTE format(
                        'REVOKE ALL PRIVILEGES ON SEQUENCE %I.%I FROM anon, authenticated',
                        item.sequence_schema,
                        item.sequence_name
                    );
                END LOOP;

                -- New application tables created by this migration owner must
                -- not silently inherit Supabase's broad API-role defaults.
                EXECUTE format(
                    'ALTER DEFAULT PRIVILEGES FOR ROLE %I IN SCHEMA public REVOKE ALL ON TABLES FROM anon, authenticated',
                    current_user
                );
                EXECUTE format(
                    'ALTER DEFAULT PRIVILEGES FOR ROLE %I IN SCHEMA public REVOKE ALL ON SEQUENCES FROM anon, authenticated',
                    current_user
                );
            END IF;
        END
        $$;
        """
    )


def downgrade() -> None:
    raise RuntimeError(
        "Migration 016 is intentionally irreversible: restoring anonymous "
        "table privileges would reintroduce the audited data-exposure risk."
    )
