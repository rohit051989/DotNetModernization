"""Conversion modes (36-COPILOT-ENHANCED-CONVERSION Part Q, "Conversion modes").

A mode is which input sets a conversion is prepared with:

- `ai-assistant`: both engines', GitHub Copilot's and Claude Code's, as one mode; Verify still asks which of the two
  did the conversion.
- an installation-specific extension's id (app.extensions), where the extension is present and enabled: only that
  extension's input set; no generated .claude/ and no generated Copilot files.

CONVERSION_MODES (backend/.env, comma-separated) names the modes this installation offers. Unset, the feature is off:
every conversion is prepared with every input set, as before modes, nothing asks, and its record names no mode. A
conversion whose record names no mode (prepared before modes, or with the feature off) counts as mode "mixed".

With several modes configured, Register asks for one and requires it; a rescan, a scope change and "Start the next
conversion" each ask, pre-selected with the repository's last choice. With one, nothing asks: that one is used. The
repository's last chosen mode is kept in `repositories.conversion_engine`, with who chose it, from which machine and
when (`conversion_engine_by`, `_on`, `_at`; its version counts the choices), and each choice is on the Activity tab.

A conversion is only ever refreshed in its own mode: when the target mode differs from the latest conversion's, the
next number is prepared, and the latest is kept, superseded (app.engine.convert.supersede).

The content model is the same for every mode, so nothing a conversion is told differs: only which files are written.
The parity test still renders every input set in memory (tests/test_engine_claude.py).
"""
import datetime

from app.engine import engines

AI = "ai-assistant"
MIXED = "mixed"
SETTING = "CONVERSION_MODES"
AI_NAME = "AI assistant (GitHub Copilot and Claude Code)"
MIXED_NAME = "mixed (every input set)"

COPILOT, CLAUDE = engines.COPILOT, engines.CLAUDE


class Unavailable(ValueError):
    """The mode is not one this installation offers: the message says which ones it does."""


def _parse(value: str | None) -> list[str]:
    out = []
    for part in (value or "").split(","):
        part = part.strip().lower()
        if part and part not in out:
            out.append(part)
    return out


def setting() -> list[str]:
    """CONVERSION_MODES as written: every value, in order, once each."""
    from app.config import settings

    return _parse(settings.conversion_modes)


def _extension(mode: str):
    from app import extensions

    hooks = extensions.get(mode)
    return hooks if hooks is not None and callable(getattr(hooks, "input_set", None)) else None


def problems(values: list[str] | None = None) -> list[str]:
    """Why CONVERSION_MODES cannot be used as written: an unknown value, or an extension's id where that extension is not
    present, has no input set or is not enabled. [] when it can (or is unset). The backend's startup log says these;
    preflight refuses them (scripts/preflight.py)."""
    from app import extensions

    out = []
    for value in setting() if values is None else values:
        if value == AI:
            continue
        hooks = _extension(value)
        if hooks is None:
            known = [AI, *(i for i in extensions.ids())]
            out.append(f"{SETTING} names '{value}', which is not a conversion mode here: use {', '.join(known)}")
        elif hooks not in extensions.enabled():
            out.append(f"{SETTING} names '{value}', but that extension is not enabled: enable it, or leave it out")
    return out


def configured() -> list[str]:
    """The modes this installation offers, in the order CONVERSION_MODES names them; [] when the feature is off. A value
    problems() refuses is left out (preflight refuses it before the backend starts)."""
    values = setting()
    bad = set()
    for value in values:
        if problems([value]):
            bad.add(value)
    return [v for v in values if v not in bad]


def on() -> bool:
    return bool(configured())


def asks() -> bool:
    """Whether a person is asked: only with several modes configured."""
    return len(configured()) > 1


def name(mode: str | None) -> str:
    """The mode as people name it: an extension's by its display name (its id when not present here)."""
    if mode in (None, MIXED):
        return MIXED_NAME
    if mode == AI:
        return AI_NAME
    hooks = _extension(mode)
    label = getattr(hooks, "label", None) if hooks is not None else None
    return label() if callable(label) else mode


def offered() -> list[dict]:
    """[{id, name}] of the configured modes."""
    return [{"id": m, "name": name(m)} for m in configured()]


def input_sets(mode: str | None) -> tuple[str, ...] | None:
    """The input sets a conversion of this mode holds: both engines for ai-assistant, the extension's own for an
    extension's mode; None (every one) for mixed."""
    if mode in (None, MIXED):
        return None
    if mode == AI:
        return engines.ENGINES
    return (mode,)


def is_extension(mode: str | None) -> bool:
    return mode not in (None, MIXED, AI)


def of_record(record: dict | None) -> str:
    """The mode a conversion was prepared with; "mixed" for one whose record names none."""
    return (record or {}).get("mode") or MIXED


def includes(record: dict | None, input_set: str) -> bool:
    """Whether a conversion holds `input_set` (an engine or an extension's id)."""
    sets = input_sets(of_record(record))
    return sets is None or input_set in sets


def engines_of(record: dict | None) -> list[str]:
    """The engines a conversion holds inputs for: both, unless its mode is an extension's."""
    return [e for e in engines.ENGINES if includes(record, e)]


def runs_in_claude_code(mode: str | None) -> bool:
    """Whether an extension's mode runs in Claude Code (its `runs_in` hook), which also reads the repository's own
    CLAUDE.md and .claude/ during the run: the Conversion tab warns."""
    if not is_extension(mode):
        return False
    hooks = _extension(mode)
    runs_in = getattr(hooks, "runs_in", None) if hooks is not None else None
    return callable(runs_in) and runs_in() == CLAUDE


def assistant_of(mode: str) -> str:
    """The assistant Verify records for a conversion of an extension's mode: the extension's own, or its id."""
    hooks = _extension(mode)
    named = getattr(hooks, "assistant", None) if hooks is not None else None
    return named() if callable(named) else mode


# The repository's own files Claude Code reads during a run, besides the conversion's own inputs.
CLAUDE_OWN_CONTEXT = ("CLAUDE.md", "CLAUDE.local.md", ".claude/")


# ---------------------------------------------------------------- the repository's choice

def last_choice(repository) -> str | None:
    """The repository's last chosen mode, or None. A value that is not a mode (an engine choice kept from before
    2026-11-23, or the per-repository option of 2026-12-16, which no installation received) is kept as it is and never
    acted on (CLAUDE.md rule 15)."""
    value = repository.conversion_engine
    if value is None or (repository.conversion_engine_version or 0) < 1:
        return None
    if value == AI or (value not in engines.ENGINES and _extension(value) is not None):
        return value
    return None


def choice_of(repository) -> dict | None:
    """{mode, name, by, on, at} of the repository's last choice, or None."""
    mode = last_choice(repository)
    if mode is None:
        return None
    return {"mode": mode, "name": name(mode), "by": repository.conversion_engine_by,
            "on": repository.conversion_engine_on,
            "at": repository.conversion_engine_at.isoformat(timespec="seconds") if repository.conversion_engine_at else None}


def target(repository) -> str | None:
    """The mode the repository's next preparation uses: None with the feature off (every input set); the one configured;
    else its last choice when that is still configured, else the first configured."""
    modes = configured()
    if not modes:
        return None
    if len(modes) == 1:
        return modes[0]
    last = last_choice(repository)
    return last if last in modes else modes[0]


def resolve(repository, requested: str | None) -> str | None:
    """The mode an action asked for, checked: what `requested` names, or, when it names none, the one configured or the
    repository's last choice. Raises Unavailable for a mode not configured, and when several are and neither a request
    nor a last choice names one. None with the feature off (a request is then ignored)."""
    modes = configured()
    if not modes:
        return None
    if requested:
        if requested not in modes:
            raise Unavailable(f"'{requested}' is not a conversion mode here: one of {', '.join(modes)}")
        return requested
    if len(modes) == 1:
        return modes[0]
    last = last_choice(repository)
    if last in modes:
        return last
    raise Unavailable(f"choose the conversion mode: one of {', '.join(modes)}")


def resolve_new(requested: str | None) -> str | None:
    """The mode Register asked for, for a repository not yet made: required when several are configured."""
    modes = configured()
    if len(modes) <= 1:
        return modes[0] if modes else None
    if not requested:
        raise Unavailable(f"choose the conversion mode: one of {', '.join(modes)}")
    if requested not in modes:
        raise Unavailable(f"'{requested}' is not a conversion mode here: one of {', '.join(modes)}")
    return requested


def remember(db, repository, mode: str | None, *, why: str) -> bool:
    """Records `mode` as the repository's last choice, with who and when, and on the Activity tab, when several modes are
    configured and it differs from the last one. True when something was recorded. The caller commits."""
    if mode is None or not asks() or mode == last_choice(repository):
        return False
    from app.auth import activity, actor as actors

    who = actors.current()
    previous = last_choice(repository)
    repository.conversion_engine = mode
    repository.conversion_engine_version = (repository.conversion_engine_version or 0) + 1
    repository.conversion_engine_by = who.label() if who else None
    repository.conversion_engine_on = who.hostname if who else None
    repository.conversion_engine_at = datetime.datetime.now(datetime.timezone.utc)
    activity.record(db, "choose conversion mode", "repository", str(repository.id),
                    summary=f"conversion mode {name(mode)} chosen {why}"
                            + (f" (was {name(previous)})" if previous else ""))
    return True
