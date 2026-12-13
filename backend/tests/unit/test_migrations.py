from pathlib import Path

from alembic import command
from alembic.config import Config
from sqlalchemy import inspect

from app.db import get_engine

BACKEND_DIR = Path(__file__).resolve().parents[2]


def test_migrations_upgrade_and_downgrade() -> None:
    config = Config(str(BACKEND_DIR / "alembic.ini"))
    command.upgrade(config, "head")
    assert "alembic_version" in inspect(get_engine()).get_table_names()
    command.downgrade(config, "base")
