"""The migrations have one head (CLAUDE.md rules 4 and 15).

Bootstrap runs `alembic upgrade head`, which refuses to run when two migrations revise the same one and nothing joins
them. That happens when a migration written on an installation (on an older revision) is imported after ours moved on:
the fix is a migration that joins the two heads, never an edit of either.
"""
import unittest
from pathlib import Path

from alembic.config import Config
from alembic.script import ScriptDirectory

BACKEND = Path(__file__).resolve().parents[1]


class OneHead(unittest.TestCase):
    def test_the_migrations_have_exactly_one_head(self):
        config = Config(str(BACKEND / "alembic.ini"))
        config.set_main_option("script_location", str(BACKEND / "alembic"))
        heads = ScriptDirectory.from_config(config).get_heads()
        self.assertEqual(len(heads), 1, f"more than one alembic head, join them with a new migration: {sorted(heads)}")


if __name__ == "__main__":
    unittest.main()
