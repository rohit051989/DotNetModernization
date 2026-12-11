"""Installation-specific extensions (app.extensions): each one's own tests, from its `tests/` folder, run here, in our
repository. Where no extension folder is present (an installation that was not delivered one), there is nothing to
test: the test below is skipped, saying so, and every other suite runs as before.

Run: python -m unittest tests.test_extensions
"""
import unittest
from pathlib import Path

from app import extensions

BACKEND = Path(__file__).resolve().parents[1]


class ExtensionsPresent(unittest.TestCase):
    def test_the_extensions_present_here(self):
        if not extensions.ids():
            self.skipTest("no installation-specific extension is present here (backend/app/extensions/<package>/): "
                          "its tests run where it is")
        for package_dir in (p for p in extensions.ROOT.iterdir() if (p / extensions.DESCRIPTION).is_file()):
            self.assertTrue((package_dir / "tests").is_dir(), f"{package_dir.name} has no tests folder")


def load_tests(loader, standard, pattern):
    suite = unittest.TestSuite([standard])
    for folder in sorted(p for p in extensions.ROOT.iterdir() if (p / extensions.DESCRIPTION).is_file()):
        if (folder / "tests").is_dir():
            suite.addTests(loader.discover(start_dir=str(folder / "tests"), pattern="test*.py", top_level_dir=str(BACKEND)))
    return suite
