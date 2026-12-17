"""What a runbook must hold: every message a person sends and every command they run is a fenced code block, so the
Conversion tab gives each one a copy button. Used by the runbook tests of both modes; not a test module itself.

Outside fenced blocks, a runbook may not have:
- a message as an inline code span after "send" or "reply" (`send \\`Continue.\\``);
- a table of replies (a header cell "Reply");
- an inline code span that is a command to run (it starts with a command: git, dotnet, python, claude, cd, npm, ...),
  other than in a table row (a guardrail named, as "no `git push`") or the note that says which command wrote the
  runbook ("> Written by").
"""
import re

COMMAND = re.compile(r"`((?:git|dotnet|python|claude|cd|npm|npx|pnpm|yarn|pip|New-Item|\.venv)\b[^`]*)`")
MESSAGE = re.compile(r"\b(?:send|reply)\b[^`.\n]{0,12}`[^`]+`", re.IGNORECASE)
FENCE = re.compile(r"^\s*(```|~~~)")


def outside_fences(text: str) -> list[str]:
    """The runbook's lines that are not inside a fenced block (the fences' own lines excluded)."""
    out, inside = [], False
    for line in text.replace("\r\n", "\n").split("\n"):
        if FENCE.match(line):
            inside = not inside
            continue
        if not inside:
            out.append(line)
    return out


def unfenced(text: str) -> list[str]:
    """Every message or command the runbook gives outside a fenced block, each "line: why"; [] when there is none."""
    problems = []
    lines = outside_fences(text)
    joined = "\n".join(lines)
    for m in MESSAGE.finditer(joined):
        problems.append(f"{m.group(0)!r}: a message to send, not in a fenced block")
    for line in lines:
        stripped = line.strip()
        if stripped.startswith("|") and re.search(r"\|\s*Reply\s*\|", stripped):
            problems.append(f"{stripped!r}: a table of replies; each reply must be a fenced block")
        if stripped.startswith("|") or stripped.startswith("> Written by"):
            continue
        for m in COMMAND.finditer(line):
            problems.append(f"{m.group(0)!r}: a command, not in a fenced block")
    return problems


def fences_balanced(text: str) -> bool:
    return sum(1 for line in text.replace("\r\n", "\n").split("\n") if FENCE.match(line)) % 2 == 0
