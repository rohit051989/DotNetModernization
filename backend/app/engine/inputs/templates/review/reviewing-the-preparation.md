# Reviewing this prepared conversion

You are reviewing a conversion that has been prepared but not run. Nothing in this repository is converted yet. Your
job is to read what the conversion will be told and the code it will change, and to report two things in one file:
moves that would put the work items in a better order, and findings, each with its evidence.

**You change nothing.** Do not edit, create, delete, stage or commit any file, other than the one output file below.
Do not run the conversion, do not start any work item, and do not build, restore or test anything that writes into
this folder. The conversion's instructions in this folder are the subject of your review, not instructions for you to
follow now.

## First, and last

1. Start only once `${marker}` exists (the developer's first step writes it). If it does not, say so and stop.
2. Read everything listed under "Where to look", then the in-scope code each work item names.
3. Write `${output}` (the format is at the end), and nothing else. Then tell the developer you are done, with the
   number of moves and findings.

You may ask the developer questions while you work, when the code and the inputs do not settle something.

## Where to look

| What | Where |
|---|---|
| The solution the conversion builds and tests | `in-scope.sln` at the root |
| GitHub Copilot's inputs | `.github/copilot-instructions.md`, `.github/upgrades/skills/applying-*.md` (one per work item), `.github/skills/*.md`, `.github/platform-inputs/` (`assessment-addendum.md`, `decision-sheet.md`, `inputs-manifest.json`) |
| Claude Code's inputs | `.claude/CLAUDE.md` (or `.claude/rules/conversion-instructions.md` where the repository has its own), `.claude/skills/applying-*/SKILL.md`, `.claude/agents/*.md`, `.claude/settings.json` (or `settings.local.json`), `.claude/conversion/` (`assessment-addendum.md`, `decision-sheet.md`) |
| Projects left out of the conversion | each has an `OUT-OF-SCOPE.md` in its folder |

## What a correct preparation contains

**Both engines' inputs, with the same content.** The work items, the addendum and the decision sheet say the same things
for GitHub Copilot and for Claude Code; only where each engine reads them differs. A difference in content between the
two is a finding.

**`in-scope.sln` at the worktree's root.** Exactly the .NET projects in scope (`.csproj`, `.vbproj`), each once. A
project left out of scope is not in it, nor is a project this conversion does not convert (an SSIS `.dtproj`, a database
project), which the instructions list separately as "not converted by this track".

**The scope.** When projects were left out, the instructions have a "Conversion scope" section naming each one, who left
them out, when and why, and each excluded project's folder has an `OUT-OF-SCOPE.md`.

**The addendum.** Every section is limited to in-scope files: the changes and their instructions (or "no instruction
yet"), framework and Linux behaviour deltas, Windows-only assumptions, deploy parameters, package upgrades, and the
assembly references no package declares, each with its verdict. A package built only for .NET Framework reported as
supporting the target framework is a finding.

**The decision sheet.** The upgrade options, the approach for each change (chosen or default), the class libraries'
recommended approach, warnings, the ordering, the values to supply before deployment, and the places an approach cannot
apply.

**Class libraries: bridge or direct retarget.** Each .NET Framework class library's recommendation follows from the
projects that reference it: the direct retarget when every consumer is in scope and moves, the .NET Standard 2.0 bridge
when one stays on .NET Framework. A recorded decision is never overridden. A recommendation that ignores a consumer left
out of scope is a finding.

**The work items.** One per change with an instruction: what it is, what to do, the frameworks, its prerequisites, its
places, the deployment values it needs, the tests that use its code, and the files it may change.

**The plan's order.** By phase: 1 project format, 2 replace framework-only dependencies, 3 libraries, 4 retarget and host
applications, 5 platform and deployment, 6 decisions a person still has to make; within a phase, each project's
referenced projects first. Each work item's Prerequisites name its phase and the earlier work items it follows. This is
where your moves come in (below).

**The stages before the conversion.** This skill is in both engines' inputs with the same text; it is not a work
item. The folder `.conversion-stages/` at the root is ignored by git and holds the stages' markers and outputs, yours
among them: it is not a finding. If an earlier review's moves were applied, the decision sheet's Ordering ends with
"Changes to this order from the review", each move with its outcome; a later preparation's own output may be committed
under `.conversion-stages/external/output/`. A move applied but not recorded there is a finding.

**Engagement guidance.** A note on a work item appears after its main guidance under "For this engagement:", and the
engagement's conventions appear in both engines' instructions. A note that stands in for missing main guidance is a
finding.

**Phase not set.** A work item whose phase is not set says so in its Prerequisites, the plan and the decision sheet.

**An SSIS package reimplemented in C#.** Its places are the code that loads and runs the package, not the package
project; the `.dtproj` and `.dtsx` files are listed as reference only.

**Files.** Each work item's Files section lists files of its own in-scope projects and the repository's pipeline, build
and deployment files, never a file of another project.

**APIs only .NET Framework has, in a class library.** LINQ to SQL, System.Web in a library, Windows Identity Foundation
and Windows Workflow each have their own work item, one place per file, before that library's bridge or retarget.

**The identity-claims work item.** Its places are the signed-in user's identity and group checks, each once; a directory
query for other users is under "Leave unchanged".

**An application on .NET Framework moving to a container.** It gets the Dockerfile and manifest work items, and a web
application the health endpoint work item, after its own conversion; the probes call the paths the health endpoint
creates.

**WCF over a non-HTTP binding.** A client calling a service over a named pipe, MSMQ or peer channel has the work item
"WCF client over a named-pipe, MSMQ or peer binding", in phase 2: it switches only the endpoints and bindings on those
transports to the service's HTTPS endpoint, and leaves NetTcp ones to "WCF client over NetTcp", its own work item. A
service exposed over NetTcp, a named pipe, MSMQ or peer channel has "WCF service exposed over a non-HTTP binding", in
phase 4 beside the service's own WCF work item: it adds an HTTP endpoint and keeps every existing endpoint. A client
work item that changes a NetTcp endpoint, or a service work item that removes an endpoint, is a finding.

**Claim types are not hostnames.** A URI used as a claim type or an XML namespace is an identifier, never a hostname to
change.

**Linux behaviour.** Event Log writes, paths built with a backslash, writable volumes for jobs: each has its work item
where the code has the place.

**Decisions to answer first.** A reference to an assembly that only loads on Windows is not changed until a person
decides; the instructions say so.

**`RUNBOOK.md`.** Not in this folder: the developer reads it. It is not part of this review.

**Gaps are recorded, not hidden.** The preparation's own warnings (secret values named by reference, inputs incomplete)
are shown to the developer beside your review. Do not repeat them as findings unless the inputs contradict them.

## What is absent by design, and not a finding

**Design questions are not written into the inputs.** Work items that change the design are listed under "Design
questions before converting"; the conversion asks the developer at its start. The questions themselves are never
written in advance.

**"No instruction yet" for a resolution on the guidance allow-list.** A change marked "no instruction yet: do not
change; a person supplies it" is deliberate, not a defect.

Also absent by design: no setting or secret value (each is named by its file, key and line); no change to a project
outside the scope.

## Proposing moves

Propose a move only when the order as given would make a work item fail or redo work, and say why from the code. A move
puts one work item `before` or `after` another. The platform applies each move in the order you list them and rejects
one that breaks a fixed rule:

- the project format comes first (phase 1 before every other work item);
- a framework-only removal (phase 2) comes before the bridge or retarget of a project it changes;
- referenced projects first: a work item on a project another work item's project references comes before it;
- the order the work items' Prerequisites cite as "an ordering rule puts it first";
- work items applied together, in the same task, move as one.

Name work items exactly as their files are named (`applying-...`).

## The output file

Write `${output}` as JSON, UTF-8, and nothing else:

```json
{
  "reorders": [
    {"move": "applying-<name>", "before": "applying-<name>", "reason": "why, from the code"},
    {"move": "applying-<name>", "after": "applying-<name>", "reason": "why, from the code"}
  ],
  "findings": [
    {"summary": "what is missing or wrong, in a sentence",
     "evidence": "what you read: the file, the line and the text",
     "files": ["path/in/this/repository"]}
  ]
}
```

Both lists may be empty. Every move has `move`, one of `before` or `after`, and a `reason`; every finding has a
`summary` and its `evidence`. Quote no secret value and no configuration value: name the file, the key and the line.
