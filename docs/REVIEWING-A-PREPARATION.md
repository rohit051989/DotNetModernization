# Reviewing a prepared conversion

For anyone asked to check a prepared conversion before it is run: a person at an installation, or an AI assistant
working for them. It says what a correct preparation contains, what is missing on purpose, who decides what, and how
to report a real gap. Read it before judging a preparation; most of what looks missing at first is absent by design.

A conversion is prepared by the last step of a repository's scan (or by "Start the next conversion", or, after its
scope changed, by the short job `conversion-rescope`, from the latest scan's results). It is a branch
and a worktree of the repository, the platform's own commits on it, and a folder of records beside it. Nothing in the
repository is converted yet: the engine (GitHub Copilot or Claude Code) does that when a developer runs it.

## Where to look

| What | Where |
|---|---|
| The conversion's mode | the Conversion tab (each conversion's mode, where modes are configured); `conversion.json` (`mode`, `modeName`, `modeChange`, `scopeChange`, `supersededBy`); no `mode`: "mixed" |
| Whose conversion, and where | the Conversion tab (grouped by owner and machine); `conversion.json` (`owner`, `machine`, `checkout`): its owner, the machine its files are on, and the clone its worktree belongs to; none: the repository's owner from before several owners, on its machine |
| The worktree and its branch | the Conversion tab, or `conversion.json` (`worktree`, `branch`) in the folder below |
| The conversion's folder | `<RUNS_DIR>/<engagement>/<repository>/conversions/<number>/`: `conversion.json`, `RUNBOOK.md` |
| What the last preparation did | `<RUNS_DIR>/<engagement>/<repository>/conversions/last-prepare.json`, shown on the Conversion tab |
| GitHub Copilot's inputs | in the worktree: `.github/copilot-instructions.md`, `.github/upgrades/skills/applying-*.md` (one per work item), `.github/skills/*.md`, `.github/platform-inputs/` (`assessment-addendum.md`, `decision-sheet.md`, `inputs-manifest.json`) |
| Claude Code's inputs | in the worktree: `.claude/CLAUDE.md` (or `.claude/rules/conversion-instructions.md` where the repository has its own), `.claude/skills/applying-*/SKILL.md`, `.claude/agents/*.md`, `.claude/settings.json` (or `settings.local.json`), `.claude/conversion/` (`assessment-addendum.md`, `decision-sheet.md`) |
| The review skill, each engine's | `.github/skills/reviewing-the-preparation.md` (GitHub Copilot) and `.claude/skills/reviewing-the-preparation/SKILL.md` (Claude Code): the same text, not a work item; none in an extension's mode |
| The stages before the conversion | the Conversion tab (each stage's status, the review's moves and findings); in the worktree, `.conversion-stages/` (ignored by git): each stage's `STARTED` marker, the review's `review/review.json`, the external preparation's `external/output/` |

`RUNS_DIR` is in the owner's `backend\.env`. The worktree and the run folder are on the machine the repository was
registered on; elsewhere the Conversion tab shows the records as that machine last published them.

## What a correct preparation contains

**Only its mode's inputs.** Where `CONVERSION_MODES` is set (from 2026-12-17), each conversion is prepared in one
conversion mode: `ai-assistant` (GitHub Copilot's and Claude Code's inputs) or an installation-specific extension's set
(the goal workflow, below), under its configured name. `conversion.json` records it (`mode`, `modeName`) and the
Conversion tab shows it. A conversion with no `mode` (before modes, or with them off) is "mixed": every input set.

- **Only that mode's files.** The branch holds that mode's generated inputs and nothing of another's: for
  `ai-assistant`, both engines' and no extension's; for an extension's mode, only its own, with no generated `.claude/`
  and no generated `copilot-instructions.md`, `.github/skills/`, `.github/upgrades/` or `.github/platform-inputs/`.
  The platform's inputs commit names an extension's mode ("Add generated conversion inputs for <name> (do not edit)").
  The runbook has only that mode's sections; its header names the mode. Another mode's generated files on the branch
  are a gap.
- **The repository's own files are untouched.** Its own `.github/workflows` and the rest of its `.github/`, and its
  own `CLAUDE.md`, are exactly as at the baseline. In an extension's mode that runs in Claude Code, the Conversion tab
  warns that the repository's own `CLAUDE.md`, `CLAUDE.local.md` or `.claude/` is read during the run; judge whether it
  contradicts the conversion's inputs.
- **"Mixed".** A conversion with every input set, prepared before modes or with them off, is judged as below. That is
  not a gap.

**Every message and command in a fenced block.** In `RUNBOOK.md`, every message the person is told to send (the first
message, each standard reply, "Continue.", the review's message, the create-goals and run messages) and every command
they are told to run (the start markers, `cd` and `claude`, the git checks, the post-check, Verify, preparing again) is
a fenced code block of its own, never inline text or a table cell (from 2026-12-18): the Conversion tab renders the
runbook as markdown and gives each block a copy button. A message or command given inline is a gap. The Conversion tab
shows only the conversion's own mode: an `ai-assistant` conversion its stages and both engines' sections, a goal
workflow conversion one card (its runbook section, **Check the goals** and **Skip**), and a "mixed" one everything, as
before.

**Both engines' inputs, with the same content.** A conversion in `ai-assistant` mode, or "mixed", is prepared for
GitHub Copilot and for Claude Code from one content model. The work items, the addendum and the decision sheet say the
same things in both; only where each engine reads them differs. A difference in content between the two is a gap. The
Conversion tab says if one engine could not be prepared (Claude Code under a repository's own `CLAUDE.md` or `.claude`
folder, named) and why.

**Its owner's scope and conversions.** A repository may have several owners (from 2026-12-18), each with their own
scope and their own conversions. Judge a conversion against its own owner's scope, as recorded (`scope` in
`conversion.json`), never another owner's. A conversion supersedes only an earlier one of the same owner: another
owner's conversion with a lower number is not superseded by it, and that is not a gap. Numbers are unique across owners,
so they need not follow each other within one owner. From 2026-12-19 the record's `scope.included` lists every project
in that conversion's scope, by path (the Scope tab's "Picked by owners" shows it); it must be exactly the projects not in
`scope.excluded`. Another owner's current conversion marking a project "picked by" them in the scope tree is
information only, never a gap.

**A superseded conversion.** A conversion is only ever refreshed in its own mode. A rescan in another mode, a scope
change (always) and Start the next conversion prepare the next number; the previous conversion keeps its own mode's
inputs, exactly as they were, whether or not it was run. Its record says `supersededBy` with the reason ("scope
changed", "mode changed", "scope and mode changed" or "new conversion started"), the change of mode with both modes by
name, who, from which machine and when; the new one records `scopeChange` and `modeChange`. Judge each conversion
against its own mode, never the latest one's.

**`in-scope.sln` at the worktree's root.** The solution the conversion builds and tests: exactly the .NET projects in
scope (`.csproj`, `.vbproj`), each once, wherever they live. A project left out of scope is not in it; neither is a
project this track does not convert (an SSIS `.dtproj`, a database project), which the instructions list separately as
"not converted by this track". The build and test commands in the instructions use it. When it holds no test project
(every test project left out of the scope), the instructions' "Build and test" says so plainly: `dotnet test
in-scope.sln` runs no test, no existing test checks the conversion, and the characterization tests go in a new test
project beside the project they test. Instructions that ask for "every test that passed before" with no test project in
the solution, and no such statement, are a gap.

**The scope.** When projects were left out, the instructions have a "Conversion scope" section naming each one, who
left them out, when and why, and each excluded project's folder has an `OUT-OF-SCOPE.md`. Claude Code's settings deny
edits inside them. A project this track does not convert is counted and listed apart, under "Not converted by this
track", in the instructions, the addendum and the decision sheet, even when the scope excluded it too: a non-.NET
project file counted among the projects outside the scope is a gap. Saving a scope that leaves out the test projects of
kept projects warns, in the Scope tab and in the save's message, that verification cannot run their tests.
Deselecting a solution keeps the test projects of the projects that stay in scope (as it keeps a project another
selected solution shares), marked "kept by" the project they test; only a test project a person deselects on its own is
left out, and then the warning says so. A React repository has the same section for an excluded `package.json` project: it is
missing from the work items, the commands and the tests, and there is no `in-scope.sln` or solution to look at.

**The addendum** (`assessment-addendum.md`), every section limited to in-scope files:

- Changes required: each change, its approach, and its instruction (a work item) or "no instruction yet" (below), or
  "no work item: every place is left unchanged" (below, "A change with no place left").
- Framework deltas and behavioural deltas on Linux, with where each is fixed. The behavioural deltas ask for one
  characterization test per distinct behaviour the sites have (format the local time, compare a deadline with it), each
  naming the sites it covers, never one per call site.
- Windows-only assumptions, deploy parameters and SOAP backends: only configuration files of in-scope projects. A file
  of an excluded project here is a gap.
- Package upgrades and their dependencies.
- Assembly references no package declares: each in-scope project's format (old-style or SDK-style), whether it uses
  packages.config, and the work item that makes it SDK-style ("Becomes SDK-style in": the SDK-style conversion, or a
  classic web project's move to ASP.NET Core), then each assembly referenced by path or from the GAC with a verdict: a NuGet package referenced by
  path (declare it as a package), a package built only for .NET Framework (it "loads on the target framework only
  through .NET Framework fallback (NU1701)": replaced, never declared as it is, with its known replacement where there
  is one), needs a replacement on Linux (a Windows-only assembly), or unknown (check it builds and loads on Linux). A
  package whose only assets are .NET Framework ones (`lib/net45` and the like) reported as "the newest version known
  to support" the target framework is a gap. A package's verdict here is the one the package replacement work item gives
  the same package version in every other project: "replace it with" the same replacement, or "no replacement is known"
  everywhere.

**The decision sheet** (`decision-sheet.md`): the answers for the engine's upgrade options (target framework, strategy,
package management and the rest), the approach for each change, marked chosen (a person decided) or default, the class
libraries' recommended approach (below), any warnings, the ordering between changes, the values to supply before
deployment, and the places an approach cannot apply.

**Class libraries: bridge or direct retarget.** For each .NET Framework class library the decision sheet recommends an
approach from the projects that reference it, with the reason: the direct retarget when every consumer is in scope and
moves to the target framework, the .NET Standard 2.0 bridge when one stays on .NET Framework (left out of the scope, not
converted by this track, an approach that keeps it there such as "Remain Windows-hosted" or the incremental adapters,
or a library itself on the bridge). With no recorded decision the conversion follows it: the direct retarget when every
library's consumers move, otherwise the bridge, which every consumer builds against. A recorded decision is never
overridden: the sheet says "Decided" and marks each library whose recommendation differs. A recommendation that ignores
a consumer left out of the scope, or a recorded decision the conversion did not follow, is a gap.

The bridge also needs each library to build for `netstandard2.0`. What the conversion leaves in a library that stops it
is listed under "What blocks netstandard2.0", one row per blocker: a place of a framework-only change left unchanged
(a directory lookup no instruction changes), an assembly referenced by path that only loads on Windows or whose support
is unknown, and a package with no supported version and no replacement. A library with blockers is recommended for the
bridge "once N blocker(s) below are decided". The bridge recommended
or applied to a library with such a blocker, and no such list, is a gap.

**The work items**, one per change with an instruction. Each holds what the change is, what to do, the frameworks it
concerns (the target framework, and each project's current framework, with how a target framework moniker writes it),
its prerequisites, its places, the deployment values it needs, the tests that use its code, and the files it may change.

**Every place, however many.** A work item lists at most 200 places in each of its lists. A longer list ends "... and N
more: every place is in `<file>`", and that file holds every place of each list, in the same form. Where each input
set keeps them, one file per work item, named for the work item:

| Input set | Places files |
|---|---|
| GitHub Copilot | `.github/platform-inputs/places/<work item>.md` |
| Claude Code | `.claude/conversion/places/<work item>.md` (the same text through the mechanics) |
| Goal workflow (an installation's own, below) | `docs/requirements/modernization/places/<work item>.md`, and `places/WI-<nn>-<name>.md` for a needs-decision work item |

They are never beside GitHub Copilot's work item, in `.github/upgrades/skills/`: every file there is taken as a work
item. A React repository's are in the same places as a .NET one's. A list cut with no pointer ("find them by the same
pattern"), a pointer to a file that is not there, or a places file missing a place, is a gap. A list of 200 or fewer
has no places file.

**Report-only resolutions.** A resolution marked "Report only" in the catalog (the resolution form; the export's
`report_only: true`) changes nothing: its work item says "Report on these places, and change nothing at them", its
output is a report in the task's notes (for Claude Code, the work item's commit message), and "Done when" asks for every
place in the report, unchanged. The goal workflow lists its places in Key files as `reference`, never `modify`. The
flag decides it, not the resolution's name: unused code and vulnerabilities' default, report only, carries it as a
factory default, and an admin may mark or clear any resolution. A report-only work item that asks for a change at its
places, or a work item that reports when its resolution is not marked, is a gap.

**Unused code and vulnerabilities.** Its default is report only (above). Under acting on the findings, its instruction
never removes a member any test project uses, whether or not the conversion builds that test project, and never edits a
test to make a removal build. A removal that does not check the tests first is a gap.

**The plan's order.** Every work item has a phase, from its catalog resolution: 1 project format, 2 replace
framework-only dependencies, 3 libraries, 4 retarget and host applications, 5 platform and deployment, 6 decisions a
person still has to make. The plan goes by phase, and within a phase each project's referenced projects first. So a
work item that removes an API only .NET Framework has (LINQ to SQL, System.Web, WIF, Windows Workflow, directory
services, a Windows-only assembly, the Event Log) comes before that library's bridge or retarget, which cannot build
while the API is still used, and the bridge's or retarget's Prerequisites name it; a class library's bridge comes
before the application that references it moves; an SSIS reimplementation comes before the job that runs the package is
retargeted; and a package replacement comes before the safe bump of the same package. The one exception: a rewrite of
LINQ to SQL to EF Core needs the target framework, so it is one task with the library's direct retarget ("Apply
**together with**", in the same task and commit). Claude Code's plan lists the steps in that order, each with its phase; the decision
sheet's Ordering lists the same order for both engines; and each work item's Prerequisites say its phase and name the
earlier work items it follows ("it changes the same project first", "it changes a project this one references"). A
work item that comes before one it depends on, or a Prerequisites section that names neither its phase nor what it
follows, is a gap.

An old-style project file and packages.config each have their own work item (convert to an SDK-style project; move to
PackageReference), done in one task, in phase 1: Claude Code's plan lists them as its first step, "in one task and one
commit", and each says "Apply **together with**" the other. The
PackageReference work item has a table, "The packages", of what each project's packages.config pins and what each
becomes: kept as a direct reference at its pinned version, or left out when restore resolves that same version through
another listed package. A package pinned higher than restore would choose is kept, at its version.

A classic ASP.NET web project (System.Web: .svc, .asmx, MVC, Web API 2, Web Forms) gets neither work item: it has no
supported SDK-style form on .NET Framework, so its WCF, ASMX or MVC work item makes it SDK-style, and moves its
packages, in its move to ASP.NET Core. An old-style project file or packages.config work item that lists a web project
is a gap. The decision sheet's Package management answer counts the packages.config projects the PackageReference work
item moves, and names each classic web project apart with the work item that moves it; the count of its places and
that answer agree. Every work item's Frameworks section names each classic web project in the conversion: "not
converted to SDK style: a classic ASP.NET project (why), replaced by the rewrite in `<its work item>`", or, with no
such work item, that its project file is left as it is. A Frameworks line writes a moniker as notation ("`v4.7`
(written `net47` as a target framework moniker)"); one that reads as saying a project is, or will be, SDK-style is a
gap.

**Each project's format transition point.** The work item that makes an old-style project SDK-style is its transition
point: the SDK-style conversion (phase 1), or, for a classic web project, its move to ASP.NET Core (phase 4). A work
item that needs the SDK-style project file (a package bump or replacement, a PackageReference change, a retarget) runs
after the transition point of each project it changes: when one of them is a web project, it moves to that phase,
after the move, and its Prerequisites say "Placed in phase 4 rather than phase 2 ... `<web project>` becomes SDK-style
only in `<its move>`". A work item that does not need the new format may run earlier. No Prerequisites claim a step
that does not apply to the work item's projects: "Apply after `applying-sdk-style-project-conversion`" appears only on a
work item that changes a project that conversion converts. A package work item on a web project placed before its
move, or naming the SDK-style conversion for the web project, is a gap.

**Package places.** A package work item's places name the package in its project (the project file, the package's id
and version), never a line of packages.config, which the move to PackageReference deletes before the package work items
run. Each package version has one verdict across the conversion: the same value in every project's place, in the
addendum and in the decision sheet; the publisher's replacement, where it names one, applies wherever the package is,
a project that references it only by path included. A place on a packages.config line, or one package version replaced
in one project and left unchanged as "no replacement" in another, is a gap.

**WCF services.** The WCF service work item's places are its services, one each: the `.svc` file that hosts it (or the
file that implements a self-hosted one), naming the service, its contract and the contract's file, and the
implementation's file. A place reading "hosting: no host found", or one place for a project with several services, is a
gap. A project with `.svc` or `.asmx` files is a web service project even without web.config or a web project
type GUID: it gets the WCF or ASMX work item, and a ".NET Framework 4.7 class library" work item that lists it is a
gap too.

Guidance names no framework version: it says "the target framework" and "the project's current framework", and each
work item's Frameworks section gives the values. A version written into a work item's text, other than the
`netstandard2.0` a .NET Standard bridge targets, is a gap.

A change kept unchanged (stays on Windows, stays on .NET Framework, kept out of the move) has a short work item of its
own: leave it as it is, change nothing, and record it as left unchanged with the reason it names. It gives no warning.

**The stages before the conversion.** The review skill, `reviewing-the-preparation`, is in each engine's inputs the
conversion has, with the same text, beside the work items and never one of them (work items are the `applying-`
skills). A conversion in an extension's mode has no review stage: the platform skips it, saying "<name>, this
conversion's mode, has no stage before the conversion". The folder
`.conversion-stages/` at the worktree's root holds each stage's marker and output; it is in the repository's local
exclude file (`.git/info/exclude`, from 2026-12-03), never in a tracked `.gitignore`, and its own `.gitignore` (`*`)
keeps it out of git too, so it never makes the conversion count as run, and nothing in it is ever staged or committed.
The verifier's "Stage output not committed" check fails, naming each file, when a branch commits anything under it. When a review's
moves or amendments were applied, the platform rendered both engines' inputs again ("Apply the review's moves and
corrections to the conversion's work items (do not edit)"; before 2026-12-03, "Reorder the conversion's work items as its
review proposed (do not edit)") and the decision sheet's Ordering ends with "Changes to this order from the review":
every move, accepted, or rejected with the fixed rule it would break (the project format first; a framework-only removal
before its project's bridge or retarget; referenced projects first; the catalog's ordering rules). Each work item's
Prerequisites follow the new order. When the external preparation ran, its output is kept where it was written, under
`.conversion-stages/external/output/`, never committed (a conversion prepared before 2026-12-03 may have it in a platform
commit, "Add the external preparation's output for the conversion (do not edit)"), after passing the secret,
self-containedness and scope checks. Only a real secret refuses it: a sensitive key with a value, a value shaped like a
secret, or a secret value of the repository's configuration; an ordinary configuration value it copies (a provider
name, a timeout) does not. An output refused for its secrets may have been kept with "Redact and keep": each secret
replaced by `[not copied: <file>, <key>, line <n>]`, the output checked again, and the stage's record on the Conversion
tab listing what was replaced. A skipped external preparation leaves no output. A move in the order that the Ordering
does not record, a rejected move that was applied anyway, a file the review or the external preparation changed outside
its folder, a secret value in the kept output, or any of it on the branch's history from this preparation, is a gap.

**Amendments from the review.** With the developer's agreement, the review may also correct this conversion's
instructions: text added to a work item, a file taken out of a work item, a work item for places nothing covered (the
approach must be the engagement's own for that change), or a move. Each one is checked on its own, and a refused one
does not stop the rest: never a file of a project outside the scope, never against the ordering's fixed rules, and its
text passes the secret and self-containedness checks. The accepted ones are applied to this conversion only, both
engines from one model: a correction appears in its work item after the main guidance (and after any engagement note),
under "**From this conversion's review:**", with a line saying the correction is followed where the two disagree; a
file taken out is gone from the work item's Files and "Files this changes", and any of its places in that file is under
"Leave unchanged"; a place added says "(added by this conversion's review)". The decision sheet has "Amendments from the
review": each amendment, accepted or refused with the reason, the person who agreed it and the review's reason. The
catalog is never changed by an amendment: each accepted one names the platform fix it suggests (the resolution's engine
guidance, the generator, or the catalog's detection or ordering), on the Conversion tab and in the export of suggested
fixes (`GET /api/review-amendments`, or `python -m app.engine.inputs.amend export`). An amendment in a work item that the
decision sheet does not record, one recorded without who agreed it, or a refused one that was applied anyway, is a gap.

**A change with no place left.** A change whose approach has an instruction but applies to none of its places (each
place is left unchanged: a directory query for other users under the identity-claims approach, say) has no work item.
The addendum's Changes table says "no work item: every place is left unchanged", naming the work item that would apply
it, and lists the change below the table; the decision sheet's Unresolved section lists its places; preparation's
`incomplete` warning names it. A decided change that vanishes without that, or a work item the addendum names as a
change's instruction whose file does not exist in either engine's inputs, is a gap. Places it should change are added by
a review amendment, or by the catalog's detection.

**Engagement guidance.** An engagement can add to the master catalog without forking it. A note on a resolution
appears in that work item's "What to do" after the master guidance, under "**For this engagement:**", with a line
saying the note is followed where the two disagree; the master text above it is the catalog's current text. The
engagement's conventions (logging, naming, error format) appear in the top-level instructions of both engines, under
"This engagement's conventions", and the design-question rule says not to ask about what they decide. A note in another
engagement's conversion, a work item whose master text is missing because a note stands in for it, or a resolution with
only a note and no warning, is a gap: a note adds to guidance, it never replaces it, so a resolution on the allow-list
still warns.

**Phase not set.** A work item whose catalog resolution has no phase says "phase not set" in its Prerequisites, in
Claude Code's plan and in the decision sheet; it is placed with phase 5, and preparation's warning names it, until an
admin sets the phase in the resolution's form.

**An SSIS package reimplemented in C#.** Its work item's places are the code that loads and runs the package (the
member calling `LoadPackage` or `Execute`, and each in-scope project referencing the SSIS runtime), not the package
project. "Files this changes" lists the `.dtproj` and each `.dtsx` as reference (read, never changed), the executing
files and project file as update, and as create the new code (a path pattern per package) and a test project beside the
executing project. The `.dtproj` is not in the addendum's table of in-scope projects. A place in the `.dtproj`, or a
`.dtproj` marked update, is a gap.

**Files.** Each work item's "Files" lists the files of its own in-scope projects and the repository's own pipeline,
build and deployment files, never a file of another project (in scope or not). Neither "Files", "Files this changes"
nor "Tests that use this code" names a file of a project left out of the scope or not converted by this track, a unit
test project's files included: a test file of an excluded test project listed to update is a gap.

**APIs only .NET Framework has, in a class library.** LINQ to SQL (`System.Data.Linq`, a `DataContext`, `.dbml` files),
System.Web in a library (`HttpContext`, an `IHttpModule`, `System.Web.Configuration`), Windows Identity Foundation
(`System.IdentityModel.Services`) and Windows Workflow (`System.Activities`, a workflow `.xaml`) each raise their own
change, one place per file. Each default is a rewrite (EF Core; the System.Web adapters, then an interface for what
they do not cover; ASP.NET Core authentication; plain code), and the rewrites are under the design questions. "Remain
Windows-hosted" is offered for each, never the default. On a library on the bridge every replacement stays buildable
for both its current framework and `netstandard2.0`. The EF Core rewrite cannot (current EF Core does not run on .NET
Framework), so it requires the direct retarget with all the library's consumers, and choosing it with the bridge
raises a warning, in the decision sheet's Warnings and in preparation's `incomplete`. The bridge and the retarget say
that a .NET Framework-only use still left is a compile error to report, never one to stub. A library's own System.Web
use is never the classic MVC / Web API change: that change needs an application (its Global.asax, web.config or a
self-hosting `Main`), and an incremental-adapters work item that lists only a library is a gap.

**The identity-claims work item.** Its places are the signed-in user's identity and group checks
(`WindowsIdentity.GetCurrent`, `UserPrincipal.Current`, `IsInRole`), each listed once, and a directory lookup of one
account's groups (its `memberOf`, by `samaccountname` or `userprincipalname`), written directly or through the code's
own directory helper: the place is the method that asks for `memberof`, with the value "directory group membership of
one account (memberOf)". Its guidance says that a place reading the groups of an account the caller passes in takes the
caller's group claims only when that account is the caller's own. A directory query for other users or groups (a
group's members, a person's details, the helper itself) is under "Leave unchanged" (a token cannot carry it) and in the
decision sheet's Unresolved. A place listed twice, a lookup of other users among the places to change, or an account's
group check through a helper left out of the places, is a gap.

**An application on .NET Framework moving to a container.** When a .NET Framework application's chosen approach lands
it in a container on the target framework (a WCF or ASMX service rewritten or moved to CoreWCF, a Windows Service or a
batch job to a container), it gets the Dockerfile and OpenShift manifest work items, in phase 5, after its own
conversion; a web application (`.svc`, `.asmx`, `.aspx`, Global.asax) also gets the health endpoint work item. One
that stays on Windows gets none of them. The manifests' liveness and readiness probes call the paths the health
endpoint work item creates (`/health/live`, `/health/ready`, port 8080); a worker or job with no HTTP endpoint gets
`tcpSocket` or `exec` probes, a CronJob none. A converted service with no way to be deployed, or probes on paths the
application does not serve, is a gap.

**WCF over a non-HTTP binding.** A client calling a service over a named pipe, MSMQ or peer channel gets "WCF client
over a named-pipe, MSMQ or peer binding", in phase 2, while its project still builds for its current framework: it
switches only the endpoints and bindings on those transports to the service's HTTPS endpoint, and leaves NetTcp ones to
"WCF client over NetTcp", its own work item for the same project. A call whose service has no HTTP endpoint yet, or a
queued call that relies on the queue while the service is down, stays unchanged and is recorded in the task's notes. A
service exposed over NetTcp, a named pipe, MSMQ or peer channel gets "WCF service exposed over a non-HTTP binding", in
phase 4 beside the service's own WCF work item: it adds an HTTP endpoint for the same contract and keeps every existing
endpoint; one that cannot run on Linux is recorded in the task's notes, never removed, as the service's CoreWCF work
item keeps a binding its new host does not support. A client work item that changes a NetTcp endpoint, or a service
work item that removes an endpoint, is a gap.

**Claim types are not hostnames.** A URI used as a claim type or an XML namespace (`http://<name>/claims/role`, a
`new Claim(...)` argument, a `DataContract` namespace) is an identifier, not an endpoint: the fully qualified hostname
work item never lists one.

**Linux behaviour.** A call to the Windows Event Log raises "Windows Event Log usage" (write the same text to standard
error); a path joined with a backslash raises "Path built with a backslash" (`Path.Combine`; file names are
case-sensitive on Linux). The CronJob work item mounts a writable volume at each path the job writes (OpenShift runs it
as an arbitrary user), sets `concurrencyPolicy: Forbid` unless overlapping runs are safe, and limits the job history.
The build section says a new test project for in-scope code is created beside the project it tests and joins the
conversion's solution.

**Decisions to answer first.** A reference to an assembly that only loads on Windows raises "Reference to an assembly
that only loads on Windows". Until a person records its decision (the replacement, or keeping the project on Windows),
the engine is told not to touch those references, and the warning below says so. Answer it before running the
conversion. An assembly another chosen resolution replaces (the SSIS runtime, under a C# reimplementation of the
package) is not that item's: the addendum's verdict says "replaced by" the work item that removes it, and the warning
names only the assemblies left. A warning that asks about a replaced assembly is a gap.

**`RUNBOOK.md`.** It names the stages first: "Before the conversion" holds the review's section for each engine and,
when enabled, the external preparation's (built from its preparation prompt file); "The conversion" holds the sections
below and, when enabled, one under the external tool's display name (built from its conversion prompt file). Each
section's first step writes its stage's start marker. It opens by sending GitHub Copilot users to section A and Claude Code users to section B. Section A:
open the solution, send the first message, standard replies, a stuck terminal, when the agent stops, verify. Section B:
start Claude Code at the worktree's root, send the first message, permission prompts, an interrupted session, check
each work item was committed, verify. Each says to expect the design questions first when there are any.

**Gaps are recorded, not hidden.** `last-prepare.json` holds the last preparation's outcome (`status`: prepared,
refreshed, kept or failed, with `message` and `details`), and two warnings shown on the Conversion tab: `warnings`
(secret values named by reference instead of quoted) and `incomplete` ("Inputs incomplete": each change that has no
instruction yet, each default answer that would keep something that cannot work on the target, each decision a person
must make first, each choice that cannot work with another, such as EF Core in a library on the bridge, and each change
with an instruction that applies to none of its places). A failed preparation is also shown under the repository's header.
Each stage before the conversion has its status on the Conversion tab (waiting, in progress, completed, refused with the
reason, skipped with the reason); the review's findings are listed there, never applied, and its amendments with their
outcome, who agreed each, and the platform fix each accepted one suggests.

**A conversion prepared after a scope change says so.** Saving a changed scope prepares the next conversion, without a
new scan: its `conversion.json` has `scopeChange` (the scope's version, who changed it, from which machine, when and
why, how many projects it leaves out, and `supersedes`, the conversion before it), and so does `last-prepare.json`
(`scopeChange`, its `message` ending "conversion N superseded"). The conversion before it has `supersededBy` (`number`,
`reason` "scope changed", `scopeVersion`, `by`, `on`, `at`) and is otherwise unchanged. Its stages start at waiting. Its
scope, in `conversion.json` (`scope`), the instructions' "Conversion scope" section and `in-scope.sln`, is the scope
version `scopeChange` names; a difference between them is a gap.

## What is absent by design, and not a gap

**An earlier conversion with a different scope.** After a scope change, the conversion before it is kept, superseded,
with its own branch, worktree, commits, scope and stages: never refreshed by a later scan, and never deleted, except
that one nobody ran can be removed from the Conversion tab by the repository's owner or an admin. Then its worktree
and branch are gone, and its `conversion.json` has `removed` (`by`, `on`, `at`, `worktree`, `branch`); its record,
runbook and stages stay. A missing branch or worktree of a conversion so marked is not a gap. The Conversion tab lists
the superseded ones apart, with how many were never run and how many were removed. Review the current conversion
against its own scope; a project the earlier one covered and this one leaves out, or the reverse, is not a gap. Its
package lookups are the latest scan's, as old as that scan: a scope change does not answer them again (a rescan does).

**Design questions are not written into the inputs.** Some resolutions change the design, not only the code (a SOAP
service becoming a REST API, a UI rewrite, a new hosting model): the catalog flags them "Confirm the design before
implementing". For each work item whose resolution is flagged, the instructions have a section, "Design questions before
converting", listing those work items and the rule: at the start of the conversion, before changing any code, the
agent asks the developer 3 to 5 questions per work item, in one round, each naming the default it will use; "Use the
defaults" accepts them all. The agent chooses the questions from the code; none is written in advance. It records every
question, default and answer in `CONVERSION-DECISIONS.md` at the worktree's root, committed with the first work item.
The verifier reports a gap if a flagged work item was changed with no answers recorded.

**"No instruction yet" for a resolution on the guidance allow-list.** Every resolution in the catalog either has
engine guidance or is on a reviewed allow-list (`backend/app/seed/data/engine_guidance_allowlist.yaml`), each entry with
its reason. A conversion that chooses an allow-listed resolution tells the engine "no instruction yet: do not change; a
person supplies it", and the warning repeats the reason. That is on purpose, not a defect; writing the guidance is
the fix, through the catalog (below).

**An npm repository's inputs are smaller.** A React / npm repository's inputs have the work items, the rules with npm's build
and test commands (`npm ci`, `npm run build`, `npm test`, per project folder) and the decision sheet. They have no assessment
addendum and no `.claude/agents/`: those are .NET's, and are not built for npm yet. A "Conversion scope" section appears only when a
`package.json` project was left out in the Scope tab. That is not a
gap in the preparation. Its record says `techStack: npm`, it has no package step and no in-scope.sln (`solution` is null), its
runbook is for VS Code and Claude Code, and Verify is refused for it for now. A work item whose npm binding was soft-deleted
in the catalog shows the item's own guidance, not the deleted binding's: that is expected.

**A React work item's "Files this changes" comes from the React impact rules**, which impact-analysis applies. Each work
item's instruction lists the files its conversion touches under the effective resolution, as for .NET: the files the
occurrences were found in, the files that import them, the project's `package.json` and lock file, its tests, and the
files the rules propose (`new: vite.config.js`). `review` means a person should check the file, not that it changes.
Until the catalog has React rules for a resolution, its table is the evidence files alone, each `update`; that is the
default rule, not a gap. A work item with no row has not been rescanned since React impact existed. Both engines
render the same table.

Also absent by design: no setting or secret value (each is named by its file, key and line); no platform document, path
or term (the engine reads only the branch); no change to a project outside the scope.

## A third input set, on an installation with the goal workflow

An installation may receive an installation-specific extension (`backend/app/extensions/<package>/`, delivered only
when asked for: `docs/VDI-SETUP.md`, "Installation-specific extensions"). The goal workflow (`goal-workflow`) is one:
where it is present and `GOAL_WORKFLOW_ENABLED` is true, it prepares the conversion for a goal-based workflow plugin
whose create-goal step writes the goals and tasks itself. Named in `CONVERSION_MODES`, it is a conversion mode, offered
under its configured name: a conversion in that mode gets only this set, with no generated `.claude/`, no generated
GitHub Copilot files under `.github/`, and no review stage. A "mixed" conversion (modes off) has it beside both
engines' inputs; an `ai-assistant` one does not have it. Where it is not present, none of this exists, and that is not a gap. Judge it as follows.

- **Where it is.** `docs/requirements/modernization/`: `README.md` (the rules, the task template's overrides for .NET,
  the work items in order), one `work-items/WI-<nn>-<name>.md` per work item, `decision-sheet.md` and
  `assessment-addendum.md`. `.conversion-goals/`: `goal-plan.md`, one `goals/<nn>-<title>.create-goal.md` per goal and
  `inputs-manifest.json`. `.goal-workflow.md` at the root. All committed in the platform's inputs commit, alone when it
  is the conversion's mode, else beside both engines' inputs. Nothing of it is under `.claude/` or `.github/`.
- **The same content as both engines.** Each work item file carries GitHub Copilot's instruction for that work item
  word for word, between two markers, with only the paths changed; the decision sheet and the addendum are the same;
  the README holds every section of the rules. A difference is a gap.
- **What the task takes.** After the instruction, "For the task": the projects bottom-up, the Key files table
  (`File | Purpose | Status`, status `modify`, `create` or `reference`, every row tagged with where it came from), what
  it depends on, and the acceptance criteria. A new production `.cs` file has a paired test row.
- **The goals.** One task per work item (work items that are one commit are one task), in the conversion's order; a
  goal holds one phase's tasks, at most eight. Each create-goal text starts with the goal's title, lists its work
  item files in order, and ends with a Clarification Record from the decision sheet.
- **Every place, and the binding's own wording.** A long list's places file is copied as
  `docs/requirements/modernization/places/<work item>.md`, the same text as both engines'; a needs-decision work item's
  long list has its own, `places/WI-<nn>-<name>.md`. A task's Key files come from the full list, never the 200 a work
  item file shows; under report only, its places are `reference`, never `modify`. The README's binding says "N/A"
  itself (BigDecimal and java.time rules, Spring profiles) and gives the integration task's *Why* as this conversion's
  (the project in the solution, its references and configuration resolving, the solution building and testing),
  never the template's service example. A path in both the excluded and the not-converted lists is named once.
- **Design questions are in the Clarification Record.** Each work item the rules' "Design questions before converting"
  lists has its own row after its approach: `Design questions for <change> (WI-nn)`, `UNRESOLVED: ask the developer;
  never guess`, asking for 3 to 5 questions answered before its task is written, recorded by the task in
  `CONVERSION-DECISIONS.md`. A design-flagged work item without its row is a gap; the post-check reports the row
  unanswered.
- **A change with no instruction yet is not left out.** Its work item file says "needs a design decision", with its
  places and the open question, and its row in the Clarification Record is `UNRESOLVED: ask the developer; never
  guess`. The developer answers it during goal creation; the platform's post-check reads the answer back.
- **No review stage for this path.** Its runbook section ("C." under its display name) is offered straight after
  preparation. The goals it creates are checked by the platform's post-check instead (**Check the goals** in its card
  on the Conversion tab, which shows nothing of the `ai-assistant` mode: no stage list, no review, no engine's
  section; **Skip**, with a reason, finishes the workflow without the check): every work item in exactly one task, in
  its goal and order; Key files unchanged; no default of another stack left unmarked; the Clarification Record
  unchanged but for the answers; nothing changed outside the goals' folder. Both engines keep their review stage. A
  default of another stack counts as marked when its line (or a heading's first line) says "N/A", "not applicable",
  "does not apply", "omit the section" or "no ... section"; anything else that names one (the template's example of
  undocumented message topics) is reported.
- **Absent by design.** The developer's email in `.goal-workflow.md` (a placeholder: never generated), any fetch or
  rebase before a task, a coverage threshold, the plugin's own name (its display name and command come from the
  installation's settings), and the goals themselves (the plugin writes them, uncommitted).
- **An installation's own templates.** An installation may replace the wording of `.goal-workflow.md`, the create-goal
  texts, the create-goals message and its runbook section (`GOAL_WORKFLOW_TEMPLATES_DIR`; preflight lists which). The
  content described above still holds: each create-goal text names its work item files in order and ends with the
  Clarification Record, and nothing in it names a secret or the platform. Wording that differs from the built-in
  templates is not a gap when preflight lists that template as overridden. An overridden create-goal text that has
  lost the numbered work item list under `## Context`, the `### Questions and Resolutions` table, the
  `## Clarification Record` heading or the instruction to start each task's title with its work item's id, or a
  create-goals message that no longer asks for the list of created goals, is a gap: the post-check reads those back
  and would report problems that are not there (`docs/VDI-SETUP.md`, "What the post-check needs from them").

## Two roles

- **Engine guidance is the standard way each kind of change is done.** It lives in the catalog, on each item (what
  the change is and why) and each resolution (what to do), the same for every engagement. The client's subject-matter
  expert reviews it once; an admin edits it in the catalog's item and resolution forms. It names frameworks by role
  ("the target framework", "the project's current framework"), never a version: each work item supplies the real
  values.
- **Design questions settle each conversion's details**: the shape of an API, the names a team uses, what to log. The
  developer running the conversion answers them, at its start, and the answers stay in that branch.

A gap in the standard way belongs in the guidance; a choice for one repository belongs in the design answers.

## Reporting a real gap

When something is missing or wrong that is not absent by design, write a hand-off for the people who fix the platform.
Change nothing yourself: no code, setting, catalog row or file. A good hand-off has:

1. **Symptom**: what you saw, where (the file in the worktree, the line in `last-prepare.json`).
2. **Evidence**: the exact text, the files, the records you read; the platform commit (`PLATFORM_SOURCE.json`, or the
   preparation's record).
3. **Root cause**: why it happens, as far as you can tell from the platform's own code and records.
4. **Suggested fix**: what would make it right, and how to prove it.

Use neutral names: "the repository", "client A", hosts as `client-a.example`. Nothing from the client's code: no
class, file, project, namespace or host name of theirs, no values, no excerpts. Describe a shape ("an old-style
console job referencing the SSIS runtime by path"), not their code.
