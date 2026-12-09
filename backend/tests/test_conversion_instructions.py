"""The Conversion tab's instruction files: the applying-*.md files the engine follows, read from the worktree on the
repository's machine and published with the conversion, so every machine shows them from the database (app.results)."""
import tempfile
import unittest
import uuid
from pathlib import Path
from unittest import mock

from fastapi import HTTPException

from app.results import conversions as shared
from app.routers import conversion


def _worktree(tmp: str) -> Path:
    wt = Path(tmp) / "wt"
    skills = wt / ".github" / "upgrades" / "skills"
    skills.mkdir(parents=True)
    (skills / "applying-path-mount-network-storage.md").write_text(
        "---\nname: x\n---\n\n# Mount network storage — Hardcoded path\n\n## Places with another decision: "
        "Log to the container's console (Log)\n", encoding="utf-8")
    (skills / "README.md").write_text("not an instruction", encoding="utf-8")
    claude = wt / ".claude" / "skills" / "applying-path-mount-network-storage"
    claude.mkdir(parents=True)
    (claude / "SKILL.md").write_text("---\nname: x\n---\n\n# Mount network storage — Hardcoded path (Claude)\n",
                                     encoding="utf-8")
    return wt


class InstructionFiles(unittest.TestCase):
    def test_each_engine_s_applying_files_are_read_with_their_title_and_text_for_publishing(self):
        with tempfile.TemporaryDirectory() as tmp:
            found = shared.instructions(str(_worktree(tmp)))
            self.assertEqual([(f["name"], f["title"]) for f in found["github-copilot"]],
                             [(".github/upgrades/skills/applying-path-mount-network-storage.md",
                               "Mount network storage — Hardcoded path")])
            self.assertIn("Places with another decision", found["github-copilot"][0]["text"])
            # Claude Code's own files, from .claude (2 Dec review), never .github's
            self.assertEqual([(f["name"], f["title"]) for f in found["claude-code"]],
                             [(".claude/skills/applying-path-mount-network-storage/SKILL.md",
                               "Mount network storage — Hardcoded path (Claude)")])
            # A worktree that is not on this machine has none, for either engine
            self.assertEqual(shared.instructions(str(Path(tmp) / "gone")), {"github-copilot": [], "claude-code": []})

    def test_on_the_repository_s_machine_each_file_has_its_path_to_open(self):
        with tempfile.TemporaryDirectory() as tmp:
            wt = _worktree(tmp)
            snapshot = {"entries": [{"number": 1, "worktree": str(wt), "instructions": shared.instructions(str(wt))}]}
            with mock.patch.object(conversion, "_repository"), \
                    mock.patch.object(conversion, "_snapshot", return_value=(snapshot, None)):
                found = conversion.list_conversion_instructions(uuid.uuid4(), 1, engine="github-copilot", db=None)
                self.assertEqual([(f.name, f.title, f.held_on) for f in found],
                                 [(".github/upgrades/skills/applying-path-mount-network-storage.md",
                                   "Mount network storage — Hardcoded path", None)])
                self.assertEqual(Path(found[0].path),
                                 wt / ".github" / "upgrades" / "skills" / "applying-path-mount-network-storage.md")
                claude_found = conversion.list_conversion_instructions(uuid.uuid4(), 1, engine="claude-code", db=None)
                self.assertEqual([f.name for f in claude_found],
                                 [".claude/skills/applying-path-mount-network-storage/SKILL.md"])
                with self.assertRaises(HTTPException) as wrong:
                    conversion.list_conversion_instructions(uuid.uuid4(), 1, engine="devin", db=None)
                self.assertEqual(wrong.exception.status_code, 422)
                with self.assertRaises(HTTPException) as missing:
                    conversion.list_conversion_instructions(uuid.uuid4(), 2, engine="github-copilot", db=None)
                self.assertEqual(missing.exception.status_code, 404)

    def test_on_another_machine_the_text_comes_from_what_its_owner_published_and_no_path_is_given(self):
        published = {"github-copilot": [{"name": ".github/upgrades/skills/applying-x.md", "title": "X — Y",
                                         "text": "# X — Y\nthe instruction"}], "claude-code": []}
        snapshot = {"entries": [{"number": 1, "worktree": r"D:\runs\owner\wt", "instructions": published}]}
        held = conversion.ConversionsHeldOut(held_on="DEVBOX-A (owner)", as_of="2026-12-09T08:00:00+00:00")
        with mock.patch.object(conversion, "_repository"), \
                mock.patch.object(conversion, "_snapshot", return_value=(snapshot, held)):
            found = conversion.list_conversion_instructions(uuid.uuid4(), 1, engine="github-copilot", db=None)
            self.assertEqual([(f.name, f.text, f.path, f.held_on) for f in found],
                             [(".github/upgrades/skills/applying-x.md", "# X — Y\nthe instruction", None,
                               "DEVBOX-A (owner)")])
            self.assertEqual(conversion.list_conversion_instructions(uuid.uuid4(), 1, engine="claude-code", db=None), [])

    def test_a_conversion_published_before_its_instruction_files_were_says_so(self):
        snapshot = {"entries": [{"number": 1, "worktree": r"D:\runs\owner\wt"}]}
        held = conversion.ConversionsHeldOut(held_on="DEVBOX-A (owner)", as_of=None)
        with mock.patch.object(conversion, "_repository"), \
                mock.patch.object(conversion, "_snapshot", return_value=(snapshot, held)):
            with self.assertRaises(HTTPException) as before:
                conversion.list_conversion_instructions(uuid.uuid4(), 1, engine="github-copilot", db=None)
            self.assertEqual(before.exception.status_code, 409)
            self.assertIn("DEVBOX-A (owner)", str(before.exception.detail))


if __name__ == "__main__":
    unittest.main()
