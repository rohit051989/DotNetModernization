"""The review's proposed reorders, checked against the plan's hard ordering rules and applied (36-COPILOT-ENHANCED-
CONVERSION "Stages before the conversion").

The review proposes moves: a work item `move`d `before` or `after` another, each with its reason. They are applied one
at a time, in the order given, each to the order the accepted moves before it left. A move is rejected, naming the
rule, when it would put any pair of work items whose order it changes against one of these:

- the project format comes first: a phase 1 work item (an SDK-style project file, PackageReference) before every other;
- a framework-only removal (phase 2) comes before the bridge or retarget (phases 3 and 4) of a project it changes;
- referenced projects first: a work item on a project another work item's project references comes before it;
- the catalog's own ordering rules ("runs before", "runs first"), which the work items' Prerequisites cite.

Work items applied together (one task and one commit) move as one; a move between them, or of one relative to the
other, is rejected. A move naming a work item the conversion does not have is rejected too. The result is the same
order for both engines: render.work_items applies it, and the decision sheet records every move with its outcome.
"""

RULE_FORMAT = "the project format comes first: a phase 1 work item comes before every other"
RULE_FRAMEWORK_ONLY = ("a framework-only removal (phase 2) comes before the bridge or retarget of a project it "
                       "changes")
RULE_REFERENCED = "referenced projects first: a work item on a project another one's project references comes first"
RULE_CATALOG = "an ordering rule of the catalog puts it first"
UNKNOWN = "not a work item of this conversion"
TOGETHER = "a work item cannot move relative to one it is applied together with, in the same task"
NO_ANCHOR = "it names neither `before` nor `after`"


def normalise(name) -> str:
    """A work item's name however the review wrote it: `applying-x`, `applying-x.md`, a path to its file."""
    text = str(name or "").strip().strip("`").replace("\\", "/")
    parts = [p for p in text.split("/") if p]
    if not parts:
        return ""
    last = parts[-1]
    if last == "SKILL.md" and len(parts) > 1:
        return parts[-2]
    return last[:-3] if last.endswith(".md") else last


def _required(a: str, b: str, ctx: dict) -> str | None:
    """The rule that requires group `a` before group `b`, or None when no hard rule orders the pair that way."""
    phase, projects, below = ctx["phase"], ctx["projects"], ctx["below"]
    if phase[a] == 1 and phase[b] != 1:
        return RULE_FORMAT
    if phase[a] == 2 and phase[b] in (3, 4) and projects[a] & projects[b]:
        return RULE_FRAMEWORK_ONLY
    if projects[a] & below[b] and not (projects[b] & below[a]):
        return RULE_REFERENCED
    if a in ctx["ruled"][b] or (a in ctx["first"] and b not in ctx["first"]):
        return RULE_CATALOG
    return None


def apply(order: list[str], moves: list[dict], ctx: dict) -> tuple[list[str], list[dict]]:
    """(the order of groups after the accepted moves; every move with its outcome). `order`: group leads in plan order;
    `ctx`: {group: {name: group}, phase, projects, below, ruled, first} as render.work_items computes them. Each outcome
    is the move as given, with `move`, `before`/`after` normalised, `outcome` accepted or rejected, and `rule`."""
    order = list(order)
    outcomes = []
    for raw in moves or []:
        move = normalise(raw.get("move"))
        before, after = normalise(raw.get("before")), normalise(raw.get("after"))
        anchor, side = (before, "before") if before else (after, "after")
        entry = {"move": move, side: anchor, "reason": str(raw.get("reason") or "").strip()}
        rule = None
        if not anchor:
            rule = NO_ANCHOR
        elif move not in ctx["group"] or anchor not in ctx["group"]:
            missing = [n for n in (move, anchor) if n not in ctx["group"]]
            rule = f"{UNKNOWN}: `{missing[0]}`" if missing else UNKNOWN
        elif ctx["group"][move] == ctx["group"][anchor]:
            rule = TOGETHER
        if rule is None:
            g, h = ctx["group"][move], ctx["group"][anchor]
            proposed = [x for x in order if x != g]
            at = proposed.index(h) + (0 if side == "before" else 1)
            proposed.insert(at, g)
            for other in order:
                if other == g:
                    continue
                was_first = order.index(g) < order.index(other)
                now_first = proposed.index(g) < proposed.index(other)
                if was_first == now_first:
                    continue                          # this pair keeps its order: the move does not touch it
                first, second = (g, other) if now_first else (other, g)
                if (broken := _required(second, first, ctx)) is not None:
                    rule = broken
                    break
            if rule is None:
                order = proposed
        outcomes.append({**entry, "outcome": "rejected" if rule else "accepted", "rule": rule})
    return order, outcomes


def describe(outcome: dict) -> str:
    """One line for the decision sheet: the move, its outcome and the rule, and the review's reason."""
    side = "before" if outcome.get("before") else "after"
    said = (f"Move `{outcome['move']}` {side} `{outcome.get(side) or ''}`: "
            + ("accepted" if outcome["outcome"] == "accepted" else f"rejected, {outcome['rule']}"))
    reason = (outcome.get("reason") or "").strip().rstrip(".")
    return said + (f". The review's reason: {reason}." if reason else ".")
