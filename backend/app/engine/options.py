"""A repository's conversion option (36-COPILOT-ENHANCED-CONVERSION Part Q, "One conversion option per repository").

Each repository has one option, chosen once by a person (its owner or an admin): GitHub Copilot, Claude Code, or an
installation-specific extension's input set (app.extensions) where one is present and enabled on the repository's
machine. Its conversions are prepared with only that option's inputs, runbook section, review stage and Verify
assistant. The content model is the same for every option, so nothing an option is told differs: only which files are
written. The parity test still renders every option in memory (tests/test_engine_claude.py).

Stored in `repositories.conversion_engine` with its version, who chose it, from which machine and when. A repository
with none (registered before options existed, until a person chooses) keeps the earlier behaviour: every conversion
is prepared with every input set, and its record says so by having no `option`.

Each conversion records the option it was prepared with (`option` in conversion.json). A conversion is only ever
refreshed with its own option: when the repository's option differs from the latest conversion's, the next preparation
makes a new conversion and marks that one superseded, naming both options (app.engine.convert).
"""
from app.engine import engines

COPILOT, CLAUDE = engines.COPILOT, engines.CLAUDE


class Unavailable(ValueError):
    """The option is not one this machine offers: the message says which ones it does."""


def _extensions() -> list:
    """The enabled extensions with an input set: each is an option."""
    from app import extensions

    return [e for e in extensions.enabled() if callable(getattr(e, "input_set", None))]


def offered() -> list[dict]:
    """[{id, name}] of the options this machine offers, in order: both engines, then each enabled extension with an
    input set, under its display name."""
    out = [{"id": e, "name": engines.NAMES[e]} for e in engines.ENGINES]
    for hooks in _extensions():
        out.append({"id": hooks.id, "name": _label(hooks)})
    return out


def _label(hooks) -> str:
    label = getattr(hooks, "label", None)
    return label() if callable(label) else hooks.id


def name(option: str | None) -> str | None:
    """The option as people name it; an extension not enabled here keeps its id. None for none."""
    if option is None:
        return None
    if option in engines.NAMES:
        return engines.NAMES[option]
    from app import extensions

    hooks = extensions.get(option)
    return _label(hooks) if hooks is not None else option


def check(option: str) -> str:
    """The option, or Unavailable naming the ones this machine offers."""
    ids = [o["id"] for o in offered()]
    if option not in ids:
        raise Unavailable(f"'{option}' is not a conversion option here: one of {', '.join(ids)}")
    return option


def is_engine(option: str | None) -> bool:
    return option in engines.ENGINES


def of_record(record: dict | None) -> str | None:
    """The option a conversion was prepared with; None for one prepared with every input set (before options, or for a
    repository with none chosen)."""
    return (record or {}).get("option")


def includes(record: dict | None, input_set: str) -> bool:
    """Whether a conversion was prepared with `input_set` (an engine or an extension's id): its option's, or every one
    when it has none."""
    option = of_record(record)
    return option is None or option == input_set


def assistant(option: str) -> str:
    """The assistant Verify records for a conversion of this option: the engine, or the extension's own."""
    if is_engine(option):
        return option
    from app import extensions

    hooks = extensions.get(option)
    named = getattr(hooks, "assistant", None) if hooks is not None else None
    return named() if callable(named) else option


def runs_in_claude_code(option: str | None) -> bool:
    """Whether the option's conversion runs in Claude Code, which also reads the repository's own CLAUDE.md and .claude/:
    Claude Code itself, or an extension that says it runs there (`runs_in`)."""
    if option == CLAUDE:
        return True
    if option is None or is_engine(option):
        return False
    from app import extensions

    hooks = extensions.get(option)
    runs_in = getattr(hooks, "runs_in", None) if hooks is not None else None
    return callable(runs_in) and runs_in() == CLAUDE


# The repository's own files Claude Code reads during a run, besides the conversion's own inputs.
CLAUDE_OWN_CONTEXT = ("CLAUDE.md", "CLAUDE.local.md", ".claude/")


def describe_change(change: dict) -> str:
    """'option changed from <old> to <new> on <date> by <person>', as the Conversion tab and the records word it."""
    import datetime

    at = change.get("at") or ""
    try:
        day = datetime.datetime.fromisoformat(at).astimezone(datetime.timezone.utc).strftime("%Y-%m-%d")
    except ValueError:
        day = at[:10]
    return (f"option changed from {change.get('fromName') or change.get('from')} to "
            f"{change.get('toName') or change.get('to')} on {day} by {change.get('by') or 'someone'}")


def chosen(repository) -> str | None:
    """The repository's option, or None when none was chosen. A value with version 0 is the engine choice of before
    2026-11-23 (set by routes since removed, never by a person choosing an option): kept as it is, never acted on, so an
    upgrade changes nothing for that repository until a person chooses (CLAUDE.md rule 15)."""
    if repository.conversion_engine is None or (repository.conversion_engine_version or 0) < 1:
        return None
    return repository.conversion_engine


def of_repository(repository) -> dict | None:
    """{option, name, version, by, on, at} of the repository's choice, or None when none was made."""
    if chosen(repository) is None:
        return None
    return {"option": repository.conversion_engine, "name": name(repository.conversion_engine),
            "version": repository.conversion_engine_version or 0, "by": repository.conversion_engine_by,
            "on": repository.conversion_engine_on,
            "at": repository.conversion_engine_at.isoformat(timespec="seconds") if repository.conversion_engine_at else None}
