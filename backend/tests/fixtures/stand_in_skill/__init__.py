"""A stand-in for the external preparation's skill, and for the people and agents who run the stages before a
conversion (36-COPILOT-ENHANCED-CONVERSION "Stages before the conversion"). Made up: no real skill, plugin or client.

- `preparation-prompt.md`, `conversion-prompt.md`: the two prompt files a configuration names. Tests copy them to a
  folder outside every repository, as the configuration requires.
- `home/`: a user's home folder where a tool has installed the made-up plugin `tidy-tools` and its skill `tidy-prep`.
- The functions below do what the runbook's steps and the agent would: write a stage's start marker, the review's
  output, the external preparation's output folder.
"""
import json
import shutil
from pathlib import Path

HERE = Path(__file__).resolve().parent
SKILL = "tidy-prep"
PLUGIN = "tidy-tools"
NAME = "Tidy Prep"


def install_prompts(folder: Path) -> dict[str, Path]:
    """The prompt files, copied to `folder` (outside every repository): {preparation, conversion}."""
    folder.mkdir(parents=True, exist_ok=True)
    out = {}
    for key in ("preparation", "conversion"):
        target = folder / f"{key}-prompt.md"
        shutil.copyfile(HERE / f"{key}-prompt.md", target)
        out[key] = target
    return out


def install_home(folder: Path) -> Path:
    """A home folder with the made-up plugin and skill installed, copied to `folder`."""
    target = folder / "home"
    shutil.copytree(HERE / "home", target, dirs_exist_ok=True)
    return target


def mark_started(worktree: Path, stage: str) -> Path:
    """The runbook's first step: the stage's start marker."""
    from app.engine import stages

    marker = worktree / stages.marker_path(stage)
    marker.parent.mkdir(parents=True, exist_ok=True)
    marker.write_text("started\n", encoding="utf-8")
    return marker


def write_review(worktree: Path, reorders: list[dict], findings: list[dict], raw: str | None = None,
                 amendments: list[dict] | None = None) -> Path:
    """What the review skill writes: its one output file (or `raw` text, for an output that fails the checks), with the
    amendments the developer agreed, when given."""
    from app.engine import stages

    out = worktree / stages.REVIEW_OUTPUT
    out.parent.mkdir(parents=True, exist_ok=True)
    data = {"reorders": reorders, "findings": findings, **({"amendments": amendments} if amendments is not None else {})}
    out.write_text(raw if raw is not None else json.dumps(data, indent=2), encoding="utf-8")
    return out


def write_external(worktree: Path, files: dict[str, str]) -> Path:
    """What the stand-in skill writes: its notes in its own output folder, then COMPLETED.md last."""
    from app.engine import external

    folder = worktree / external.OUTPUT_DIR
    folder.mkdir(parents=True, exist_ok=True)
    for name, text in files.items():
        (folder / name).parent.mkdir(parents=True, exist_ok=True)
        (folder / name).write_text(text, encoding="utf-8")
    done = worktree / external.DONE_FILE
    done.write_text("Wrote " + ", ".join(sorted(files)) + ".\n", encoding="utf-8")
    return done
