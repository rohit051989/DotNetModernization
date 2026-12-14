$title

## Description

Phase $phase of the upgrade of this repository to $target_framework: $phase_name. $task_count task(s), one per entry below, in this order.

## Context (binding: read before decomposing)

- Requirements: `$readme` and these work items, in this order:
$work_items
- One task per entry above, in this order: a work item is never split, merged with another entry or left out.
- Start each task's title with its work item's id (`WI-03`): the goals are checked by it.
- For each task take, from its work item file: Where from its Places; Key files from its "Key files" table, row for row, unchanged; Depends On from its "Depends on"; Module from its "Projects, bottom-up"; Acceptance criteria from its "Acceptance criteria"; Pitfalls from its "Places with another decision", "Places that need no change" and "Leave unchanged".
- Apply the README's "Binding for every task": the template's defaults for another stack do not apply; mark such a section N/A, with the reason. Wherever a goal or task sums up that binding, keep its "N/A" wording.
- The integration task's *Why*: replace the template's service example (its pipeline map and message topics) with this conversion's: the project is in the solution, its project references and configuration files resolve, and the solution builds and its tests pass.
- Build and test, for every task: `$build`; `$test`.

## Constraints (must not violate)

- Change only the projects in scope; never a place a work item says to leave unchanged.
- Never invent a file path, an approach or a value: cite the work item file.
- The decisions in the Clarification Record below are binding: ask no question about them. Ask the developer only the questions marked unresolved, before writing their tasks, and never guess an answer.

## Non-goals

- The work items of the other goals (`$goal_plan`).

## Clarification Record

Generated from `$decision_sheet` at commit `$commit`.

### Questions and Resolutions

| # | Ambiguity | Why it matters | Default | Resolution | How resolved |
|---|---|---|---|---|---|
$record_rows
### Scope decisions

- In scope: $in_scope [SOURCED: decision-sheet.md]
- Not converted: $not_converted [SOURCED: decision-sheet.md]
- Order: the tasks above, in that order [SOURCED: $goal_plan]
