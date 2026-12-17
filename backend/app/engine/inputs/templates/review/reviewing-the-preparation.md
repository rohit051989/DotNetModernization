# Reviewing this prepared conversion

You are reviewing a conversion that has been prepared but not run. Nothing in this repository is converted yet. Your
job is to read what the conversion will be told and the code it will change, and to report three things in one file:
moves that would put the work items in a better order, amendments that correct this conversion's instructions (each
agreed with the developer first), and findings, each with its evidence.

**You change nothing.** Do not edit, create, delete, stage or commit any file, other than the one output file below.
Do not run the conversion, do not start any work item, and do not build, restore or test anything that writes into
this folder. The conversion's instructions in this folder are the subject of your review, not instructions for you to
follow now.

## First, and last

1. Start only once `${marker}` exists (the developer's first step writes it). If it does not, say so and stop.
2. Read everything listed under "Where to look", then the in-scope code each work item names.
3. Write `${output}` (the format is at the end), and nothing else. Then tell the developer you are done, with the
   number of moves, amendments and findings.

You may ask the developer questions while you work, when the code and the inputs do not settle something. **Agree each
amendment with the developer before you write it**: say what it changes and why, from the code, and write it only when
they agree, with their name. One they decline is not written; record it as a finding if it still matters.

## Where to look

| What | Where |
|---|---|
| The solution the conversion builds and tests | `in-scope.sln` at the root |
| GitHub Copilot's inputs | `.github/copilot-instructions.md`, `.github/upgrades/skills/applying-*.md` (one per work item), `.github/skills/*.md`, `.github/platform-inputs/` (`assessment-addendum.md`, `decision-sheet.md`, `inputs-manifest.json`) |
| Claude Code's inputs | `.claude/CLAUDE.md` (or `.claude/rules/conversion-instructions.md` where the repository has its own), `.claude/skills/applying-*/SKILL.md`, `.claude/agents/*.md`, `.claude/settings.json` (or `settings.local.json`), `.claude/conversion/` (`assessment-addendum.md`, `decision-sheet.md`) |
| Projects left out of the conversion | each has an `OUT-OF-SCOPE.md` in its folder |

## What a correct preparation contains

**Only its mode's inputs.** The conversion is prepared in one conversion mode, which the runbook's header names when
there is one; this review is part of a mode with both assistants' inputs. Only that mode's inputs are on the branch: an
extension's generated files being absent is not a finding, and finding them on the branch is. The repository's own
`.github/` files and its own `CLAUDE.md` are as at the baseline; one the platform's commits changed is a finding.

**Every message and command in a fenced block.** In the runbook, every message the person is told to send and every
command they are told to run is a fenced code block of its own, never inline text or a table cell. One given inline is
a finding.

**Both engines' inputs, with the same content.** The work items, the addendum and the decision sheet say the same
things for GitHub Copilot and for Claude Code; only where each engine reads them differs. A difference in content
between the two is a finding.

**Its owner's scope and conversions.** A repository may have several owners, each with their own scope and
conversions: judge this one against the scope it was prepared with, which its instructions name, never another owner's.
A conversion of another owner with a lower number is not superseded by this one, and that is not a finding.

**A superseded conversion.** A later conversion, in another mode or another scope, does not change this one: judge it
against its own mode and scope, never the latest conversion's.

**`in-scope.sln` at the worktree's root.** Exactly the .NET projects in scope (`.csproj`, `.vbproj`), each once. A
project left out of scope is not in it, nor is a project this conversion does not convert (an SSIS `.dtproj`, a database
project), which the instructions list separately as "not converted by this track". When it holds no test project,
the instructions say so plainly: `dotnet test in-scope.sln` runs no test.

**The scope.** When projects were left out, the instructions have a "Conversion scope" section naming each one, who left
them out, when and why, and each excluded project's folder has an `OUT-OF-SCOPE.md`. A project not converted by this
track is counted and listed apart, never among the projects outside the scope.

**The addendum.** Every section is limited to in-scope files: the changes and their instructions (or "no instruction
yet"), framework and Linux behaviour deltas, Windows-only assumptions, deploy parameters, package upgrades, and the
assembly references no package declares, each with its verdict, and the work item that makes each project SDK-style.
A package built only for .NET Framework reported as supporting the target framework is a finding. Characterization
tests are asked for one per distinct behaviour, not one per site.

**The decision sheet.** The upgrade options, the approach for each change (chosen or default), the class libraries'
recommended approach, warnings, the ordering, the values to supply before deployment, and the places an approach cannot
apply.

**Class libraries: bridge or direct retarget.** Each .NET Framework class library's recommendation follows from the
projects that reference it: the direct retarget when every consumer is in scope and moves, the .NET Standard 2.0 bridge
when one stays on .NET Framework. A recorded decision is never overridden. A recommendation that ignores a consumer left
out of scope is a finding. What stops a library building for `netstandard2.0` (a framework-only API left unchanged, a
Windows-only or unknown assembly, a package with no supported version and no replacement) is listed under "What blocks
netstandard2.0"; the bridge for such a library with no list is a finding.

**The work items.** One per change with an instruction: what it is, what to do, the frameworks, its prerequisites, its
places, the deployment values it needs, the tests that use its code, and the files it may change.

**Every place, however many.** A work item lists at most 200 places in each list; a longer one ends "... and N more:
every place is in" a places file, `places/<work item>.md` beside the decision sheet, which holds every place of each
list. A cut list with no pointer, a pointer to a file that is not there, or a places file missing a place, is a
finding.

**Report-only resolutions.** A work item that says "Report on these places, and change nothing at them" changes nothing at its
places and reports every one of them in the task's notes. A change at one of them is a finding.

**Unused code and vulnerabilities.** Under report only, the rule above. Under acting on the findings, it never removes a
member any test project uses, built in this conversion or not, and never edits a test to make a removal build.
Otherwise it is a finding.

**The plan's order.** By phase: 1 project format, 2 replace framework-only dependencies, 3 libraries, 4 retarget and host
applications, 5 platform and deployment, 6 decisions a person still has to make; within a phase, each project's
referenced projects first. Each work item's Prerequisites name its phase and the earlier work items it follows. This is
where your moves come in (below).

**Each project's format transition point.** An old-style project becomes SDK-style in the SDK-style conversion, or, for
a classic web project, in its move to ASP.NET Core. Every work item's Frameworks section names each classic web project as not
converted to SDK style, replaced by the rewrite in its work item; a Frameworks line that reads as saying such a project
is SDK-style is a finding. A work item that needs the SDK-style project file (a package bump
or replacement, a retarget) runs after that point on every project it changes, and says so; no Prerequisites name the
SDK-style conversion for a project it does not convert. Otherwise it is a finding.

**Package places.** A package work item's places name the package in its project, never a packages.config line, and
one package version has one verdict in every project, the addendum and the decision sheet. Otherwise it is a finding.

**WCF services.** The WCF service work item's places are its services, each `.svc` file with its contract; "hosting:
no host found" as a place is a finding.

**The stages before the conversion.** This skill is in the inputs of each assistant the conversion is prepared for,
with the same text; it is not a work item. The folder `.conversion-stages/` at the root is ignored by git (the local exclude file) and holds the stages' markers and outputs, yours
among them: it is not a finding. If an earlier review's moves were applied, the decision sheet's Ordering ends with
"Changes to this order from the review", each move with its outcome; a later preparation's own output is kept, never
committed, under `.conversion-stages/external/output/`. A move applied but not recorded there is a finding.

**Amendments from the review.** If an earlier review's amendments were applied, the decision sheet has "Amendments from
the review", each with its outcome, the person who agreed it and the reason; an accepted correction appears in its work
item under "From this conversion's review:", after the main guidance, and a place it added says "added by this
conversion's review". An amendment applied but not recorded there, or one recorded without the person who agreed it, is
a finding.

**A change with no place left.** A change whose approach has an instruction but applies to none of its places has no
work item: the addendum's Changes table says "no work item: every place is left unchanged", lists it below the table,
and the decision sheet's Unresolved section lists its places. A change that vanishes without that, or a work item the
addendum names as a change's instruction whose file does not exist, is a finding; places it should change are an
amendment that adds them.

**Engagement guidance.** A note on a work item appears after its main guidance under "For this engagement:", and the
engagement's conventions appear in both engines' instructions. A note that stands in for missing main guidance is a
finding.

**Phase not set.** A work item whose phase is not set says so in its Prerequisites, the plan and the decision sheet.

**An SSIS package reimplemented in C#.** Its places are the code that loads and runs the package, not the package
project; the `.dtproj` and `.dtsx` files are listed as reference only.

**Files.** Each work item's Files section lists files of its own in-scope projects and the repository's pipeline, build
and deployment files, never a file of another project. Neither Files, "Files this changes" nor "Tests that use this
code" names a file of a project left out of scope, its test projects' files included.

**APIs only .NET Framework has, in a class library.** LINQ to SQL, System.Web in a library, Windows Identity Foundation
and Windows Workflow each have their own work item, one place per file, before that library's bridge or retarget.

**The identity-claims work item.** Its places are the signed-in user's identity and group checks, each once, a lookup
of one account's groups (`memberof`) through the code's own directory helper included; a directory query for other
users (a group's members, a person's details, the helper itself) is under "Leave unchanged".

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

**A conversion prepared after a scope change says so.** The developer's records name the scope change that created this
conversion, if one did. In the worktree, the scope it was prepared with is the instructions' "Conversion scope" section
and `in-scope.sln`: the two must agree with each other, and every work item must stay inside them.

## What is absent by design, and not a finding

**An earlier conversion with a different scope.** This conversion may supersede an earlier one, kept on its own branch
with the scope it had, or removed if nobody ran it (its record says `removed`; its branch and worktree are gone). Judge
this one by its own scope only: a project the earlier one covered and this one leaves out,
or the reverse, is not a finding.

**Design questions are not written into the inputs.** Work items that change the design are listed under "Design
questions before converting"; the conversion asks the developer at its start. The questions themselves are never
written in advance.

**"No instruction yet" for a resolution on the guidance allow-list.** A change marked "no instruction yet: do not
change; a person supplies it" is deliberate, not a defect.

**An npm repository's inputs are smaller.** A React / npm repository's inputs have the work items, the rules with npm's build
and test commands (`npm ci`, `npm run build`, `npm test`, per project folder) and the decision sheet. They have no assessment
addendum and no helper agents: those belong to .NET. A "Conversion scope" section appears only when a `package.json` project was
left out in the Scope tab. That is not a gap in the preparation. Its
record says it is of the npm tech stack, it has no package step and no in-scope solution, and its runbook is for VS Code and
Claude Code.

**A React work item's "Files this changes" comes from the React impact rules.** Each work item's instruction lists the
files its conversion touches under the effective resolution, as for .NET: the files the occurrences were found in, the files
that import them, the project's `package.json` and lock file, its tests, and the files the rules propose (`new: vite.config.js`).
`review` means a person should check the file, not that it changes. Until the catalog has React rules for a resolution, its
table is the evidence files alone, each `update`; that is the default rule, not a gap. A work item with no row has not been
rescanned since React impact existed. Both engines render the same table.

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

## Proposing amendments

An amendment corrects what this conversion is told, for this conversion only. Propose one only when the code shows the
instructions would make the conversion do something wrong or leave something out, and **write it only once the
developer has agreed it**, naming them in `agreedBy`. Four kinds:

- `instruction`: text added to one work item (`workItem`, `text`): a correction or a missing step, in the work item's
  own terms. It is shown after the work item's steps, and where the two disagree, the correction wins.
- `remove-file`: a file taken out of one work item (`workItem`, `file`): out of its Files and "Files this changes"; any
  of its places in that file is left unchanged.
- `add-work-item`: places nothing covers, for a change's approach (`resolution`: the work item's name it has or would
  have, `applying-...`, from the addendum's Changes table; ask the developer when the inputs do not name it), with
  `places`, each a `file` and its `line`. The approach must be this conversion's own for that change; choosing another
  is a decision for the developer to record, never an amendment.
- `reorder`: a move, as above (`move`, `before` or `after`).

The platform checks each one on its own and applies the rest when one is refused: never a file of a project outside
the scope, never against the fixed rules above, and no secret or configuration value and nothing outside this
repository in its text or reason. Each one is recorded in the decision sheet with the person who agreed it.

## The output file

Write `${output}` as JSON, UTF-8, and nothing else:

```json
{
  "reorders": [
    {"move": "applying-<name>", "before": "applying-<name>", "reason": "why, from the code"},
    {"move": "applying-<name>", "after": "applying-<name>", "reason": "why, from the code"}
  ],
  "amendments": [
    {"kind": "instruction", "workItem": "applying-<name>", "text": "the correction",
     "agreedBy": "the developer's name", "reason": "why, from the code"},
    {"kind": "remove-file", "workItem": "applying-<name>", "file": "path/in/this/repository",
     "agreedBy": "the developer's name", "reason": "why, from the code"},
    {"kind": "add-work-item", "resolution": "applying-<name>",
     "places": [{"file": "path/in/this/repository", "line": 42}],
     "agreedBy": "the developer's name", "reason": "why, from the code"},
    {"kind": "reorder", "move": "applying-<name>", "before": "applying-<name>",
     "agreedBy": "the developer's name", "reason": "why, from the code"}
  ],
  "findings": [
    {"summary": "what is missing or wrong, in a sentence",
     "evidence": "what you read: the file, the line and the text",
     "files": ["path/in/this/repository"]}
  ]
}
```

Every list may be empty. Every move has `move`, one of `before` or `after`, and a `reason`; every amendment has its
`kind`, what that kind needs, `agreedBy` and a `reason`; every finding has a `summary` and its `evidence`. Quote no
secret value and no configuration value: name the file, the key and the line.
