from pathlib import Path

from alembic.config import Config
from alembic.script import ScriptDirectory

from app.worker import get_schema_head


def test_worker_uses_current_alembic_head() -> None:
    backend_dir = Path(__file__).resolve().parents[1]
    config = Config(str(backend_dir / "alembic.ini"))
    config.set_main_option("script_location", str(backend_dir / "migrations"))

    assert get_schema_head() == ScriptDirectory.from_config(config).get_current_head()
    assert get_schema_head() != "009"
