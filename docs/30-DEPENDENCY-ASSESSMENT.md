# 30 — `dependency-assessment`: Dependency Upgrade Assessment

New lifecycle step `dependency-assessment`. Owner: **P**, with an advisory **S** sub-task. Job:
`phase0-repository-discovery`, after `outbound-invocation-inventory` and **before** item detection.
Implemented in **C# / .NET** in the `application-fingerprinting` solution, invoked via the `process` adapter.

Determines, for every third-party package a project uses, whether it can move to the
engagement's target framework, what version it should move to, and which lines of code
break when it does.

---

## Part A — Why it exists and where it sits

### The gap

Moving to .NET 10 is rarely just a framework retarget. Packages must move too, and a
newer package version frequently renames types, removes members or changes signatures.
So upgrading a library is a version bump **plus** changes to every call site using an
API that moved. For a .NET Framework estate this is often the larger share of the work.

### Placement: before item detection

Inserted between `outbound-invocation-inventory` and `item-detection`, so every later step
moves down one place. Slugs are unchanged.

The reason it precedes item detection: its findings are emitted as **signals**. Item
detection then matches catalog items against them exactly as it does every other
signal, and dependency upgrades become ordinary occurrences in the work list, flowing to
decisions and conversion with no special handling. Placed after item detection, its
findings would need a parallel pipeline.

This step is therefore registered as a signal **producer**, declaring its emitted
signals alongside the `application-fingerprinting` extractors.

---

## Part B — Deterministic version lookup

### B1. No LLM in the lookup

Finding versions is a factual lookup with one correct answer, and an authoritative source
exists. An LLM's knowledge is dated and it would confidently report stale versions. All
lookup is deterministic, via the NuGet protocol.

The LLM role is confined to explaining breaking changes — Part E.

### B2. Artifactory resolution — private artifactories first

| Situation | Artifactories used |
|---|---|
| `NuGet.config` declares package sources | **Those sources**, in declared order |
| No `NuGet.config`, or no sources declared | **nuget.org** as fallback |

Resolve `NuGet.config` the way the NuGet client does: repository-level, then user, then
machine, honouring `<clear/>`.

Record per lookup which artifactory answered:

- `feed_source`: `client_feed` or `nuget_org_fallback`, by the feed that answered (1.12.0; before it, any private
  artifactory made every answer `client_feed`, even one nuget.org gave: a nuget.org declared beside a private
  artifactory is `nuget_org_fallback`, and the page says "public artifactory (nuget.org)")
- `feed_name`: the source's configured name

**A `<clear/>` is deliberate.** A bank that clears nuget.org and points only at
Artifactory has decided what may be used. Respect it: when private artifactories are configured,
they are the authority, in declared order, and a package one of them holds is answered by it. **Since
1.12.0, nuget.org answers a package none of them holds** (below), `<clear/>` or not.

**The nuget.org fallback for a package on no private artifactory (1.12.0).** Private first. When every
private artifactory answered, none holds the package, and nuget.org does, nuget.org answers: the package is
assessed in full, `feed_source` is `nuget_org_fallback` and `feed_name` is `nuget.org`. It is treated as plainly
found: no `not_in_client_feed` is set, only a `listingNote` naming the artifactories tried ("not on artifactory;
answered by nuget.org"). A package on neither stays `unknown` (`not_on_feed`). An artifactory that fails
(unreachable, login rejected) is not "not found": the package stays `unknown` (`feed_unreachable`, `feed_auth`) and
nuget.org never steps in, since the failed one could hold a newer version. A package a private artifactory holds in
prereleases only is not this case either. The fallback needs the nuget.org lookup that `compare_public_feed`
(default `true`) turns on, so with it `false` nothing changes. It adds no network call: the comparison's lookup is
the one reused. A nuget.org that holds only unlisted versions of the package does not answer.

**A declared nuget.org is one of the declared sources.** A `NuGet.config` that lists an
internal feed *and* nuget.org (AccountsApi: `../EnterprisePackages/feed` beside nuget.org)
makes both the authority, in declared order (1.3.0; before it, nuget.org was dropped as soon
as a private artifactory existed, so every public package read "not on the private artifactory"). The public
comparison of B3 is then not needed: it runs only when nuget.org is not declared.

### B3. The private-artifactory gap

When private artifactories are configured, also query nuget.org **for comparison** — where network policy
allows. For a package a private artifactory holds, it is never the answer (for a package none holds, see the
fallback in B2). If a newer compatible version exists publicly
but not in the private artifactory, set `not_in_client_feed` with both versions:

> Latest public compatible: 13.0.3 — latest in Artifactory: 12.0.1

That is a governance finding: the version exists, but the client has not approved or
mirrored it. Configurable via `compare_public_feed`, default `true`; skipped cleanly if
nuget.org is unreachable.

### B4. Credentials

Artifactories typically require authentication. Use the NuGet client's own credential
resolution — `packageSourceCredentials`, environment variables, credential providers.

**Nothing derived from an artifactory credential is ever persisted**, the same invariant as
connection strings in docs/21 Part G. Artifactory URLs are stored with userinfo, query and
fragment stripped, per `outbound-invocation-inventory`'s normalisation.

### B5. The repository stays read-only

`dotnet restore` writes `obj/` and `project.assets.json` into the repository, which the steps
`repository-ingest` through `item-detection` must never do. So:

- direct dependencies come from `solution-discovery`'s `project_packages` — no restore needed
- metadata and package contents are fetched with NuGet's protocol libraries into a cache
  **outside** the repository
- transitive dependencies, if enabled, are resolved by restoring a **copy** of the project
  file and `NuGet.config` in a scratch directory — never in place

`git status` must be clean after the step.

### B6. Lookup cache and determinism

This step depends on external state: a package published tomorrow changes today's answer.
It cannot be deterministic across time, and pretending otherwise would be wrong.

So determinism is defined **against a lookup cache**:

- a `package_lookup_cache` table keyed by `(feed_url_normalised, package_id)` holding the
  version list, deprecation, vulnerability and target-framework data, with `fetched_at`
- a rescan reuses cache entries younger than `lookup_cache_ttl_hours`, default 24
- **two runs against the same cache produce identical artifacts**
- `force_refresh` bypasses the cache
- the cache snapshot time is recorded in `StepOutput.metadata`, per the volatile-field
  pattern, so a result is always read alongside when it was true
- `lookup_offline` (scanner 1.4.1; job parameter `lookup_offline`, default false): every
  answer comes from the cache whatever its age, a package the cache does not hold is reported
  as not answered, and no package file is downloaded: no artifactory is contacted. An experiment's
  verifier runs this way against the experiment's frozen snapshot
  (36-COPILOT-ENHANCED-CONVERSION Part L)
- a version newer than every version the lookup answers know (scanner 1.4.3) is outcome
  `current`, reason "newer than the lookup answers: ...": a release published after they were
  taken. An engine run looks up live artifactories and is not penalised for a newer valid release; before
  1.4.3 it was `no_compatible_version`, which raised a replacement work item
- no recommended version carries a known advisory (scanner 1.5.0, artifact 1.5.0). When the
  newest version supporting the target has one, the newest without one, not below the current
  version, is recommended. When there is none, the package stays at its version (outcome
  `current` if that version supports the target), and nothing with an advisory is asked for.
  `vulnerable.fixedIn` names the version that fixes the advisory, or is null. The
  PACKAGE_VULNERABLE value ends "fixed in V" or "no release without a known advisory yet"
- a retired package's replacement is given a version (scanner 1.5.0):
  `deprecated.replacementVersion`, the replacement's newest release within the publisher's range
  that is stable, listed, not deprecated, free of known advisories and supports the target. The
  PACKAGE_DEPRECATED value reads "replacement New V". When none qualifies, it reads
  "replacement New; no release of it supports the target without a known advisory"

### B7. Unreachable artifactories

An artifactory that cannot be reached yields outcome `unknown` with the reason. Never guess, never
silently substitute another artifactory.

Since artifact 1.7.0 (scanner 1.8.0) an `unknown` package also says why, as a code
(`38-PACKAGE-ACCESS.md`): `unknownCause` is `feed_auth` (an authority artifactory answered 401 or 403),
`feed_unreachable` (any other failure to reach one; when both occur `feed_auth` wins), `not_on_feed`
(every authority artifactory answered and none holds the package) or `version_unresolved` (the
`PackageReference` version could not be read). `failedFeeds` (name, normalised url, `auth` or
`unreachable`, HTTP status) goes with the first two, `consultedFeeds` (name, normalised url) with
`not_on_feed`. A lookup answered offline from a frozen snapshot has no cause. No credential, userinfo or
query string is ever in these fields (B4). Since artifact 1.9.0 (scanner 1.10.0) a fifth cause, `only_unlisted`, with
`unlistedFeeds`: see "Unlisted versions" below.

---

## Part C — Per-package assessment

### C1. Target framework

From the engagement's `target_framework` parameter — `net10.0` for TestClientA and
TestClientB.

### C2. Upgrade outcome — one value

| Outcome | Meaning |
|---|---|
| `current` | Already on the latest version supporting the target |
| `upgrade_safe` | A newer compatible version exists and nothing the code calls changed |
| `upgrade_breaking` | A newer compatible version exists and the code calls a changed API |
| `no_compatible_version` | No version supports the target framework |
| `framework_provided` | (1.4.0) The target's shared framework already provides the package at a version it carries: remove the reference, do not upgrade it |
| `unknown` | Could not be determined — reason recorded |

The **recommended version** is the latest version that supports the target framework,
from the authoritative artifactory. Not merely the latest version: a package's newest release
may have dropped a framework the project still needs.

### C3. Flags — orthogonal, may co-occur

| Flag | Meaning |
|---|---|
| `deprecated` | Publisher deprecated the current version, with its reasons and any suggested replacement recorded, and its **scope** (1.3.0, below). For a deprecated package, upgrading does not clear this |
| `vulnerable` | Known advisories against the current version, with severity. Records whether the recommended version resolves them |
| `not_in_client_feed` | A newer compatible version exists publicly but not in the client feed |

A package may be `upgrade_breaking` **and** `vulnerable` **and** `deprecated` at once.
That is why these are flags rather than outcomes.

**Deprecation scope (1.3.0).** NuGet deprecates versions, not packages, with reasons `Legacy`,
`CriticalBugs` or `Other` and an optional alternate package. The scope is read from the reasons
and the package's other versions, all cached in `package_lookup_cache`:

| Scope | When | Means |
|---|---|---|
| `package` | No newer listed version is free of deprecation, or the reason is `Legacy` and the publisher names a different package as successor | Retired: replace it (`package-replacement-required`) |
| `version` | A newer version is not deprecated and no successor package is named | A maintained package's old release (a vulnerability, "move to latest"): the upgrade the outcome already describes resolves it |

`deprecation.newestNotDeprecated` names the release that resolves a version deprecation;
`package_assessments.deprecation_scope` stores the scope. On eShopOnWeb: xunit 2.7.0 (Legacy,
successor xunit.v3) and AutoMapper.Extensions.Microsoft.DependencyInjection 12.0.1 (Legacy,
successor AutoMapper) are packages; Azure.Identity 1.10.4 (Other), MSTest 3.2.2 and
System.IdentityModel.Tokens.Jwt 7.3.1 (Legacy, no successor, newer versions maintained) are versions.

### C4. Safe versus breaking — two methods

**Semver first pass, always.** A major version change is presumed breaking; minor and
patch presumed safe. Cheap and always available, but a heuristic.

**API comparison, refining it.** Download the current and recommended versions to the
cache, extract each assembly for the relevant target framework, and compare their public
surface. ApiCompat or reflection-based comparison. Produces the precise list of removed
types, removed members and changed signatures.

Then intersect with the code: find call sites of each changed member. Syntax search,
guarded by `using` of the package's namespaces — the same approach as `application-fingerprinting`'s
`SYSTEM_DRAWING_USAGE`, so confidence below 1.0.

Record `classification_method`: `api_diff` or `semver_heuristic`. An API diff showing no
change to anything the code calls makes a major version `upgrade_safe`; a minor version
whose diff hits a call site becomes `upgrade_breaking`. **The diff overrides the
heuristic.**

When assemblies cannot be obtained, fall back to semver, mark the method, and lower
confidence.

---

## Part D — Signals, items and occurrences

### D1. Emitted signals

| Signal | Type | Evidence |
|---|---|---|
| `PACKAGE_UPGRADE_SAFE` | `PACKAGE` | The `PackageReference` line. Value: `{id} {from} -> {to}` |
| `PACKAGE_UPGRADE_BREAKING` | `API_INVOCATION` | **Each affected call site.** Value: `{id} {from} -> {to}: {member}` |
| `PACKAGE_NO_COMPATIBLE_VERSION` | `PACKAGE` | The `PackageReference` line |
| `PACKAGE_DEPRECATED` | `PACKAGE` | The `PackageReference` line. Value (1.3.0): `{id} {from}: package deprecated ({reasons}); replacement {alt} {range}` or `...; no suggested replacement`, or `{id} {from}: version deprecated ({reasons}); {newest} is not` |
| `PACKAGE_VULNERABLE` | `PACKAGE` | The `PackageReference` line. Value carries the highest severity |
| `PACKAGE_NOT_IN_CLIENT_FEED` | `PACKAGE` | The `PackageReference` line. Value carries both versions |
| `PACKAGE_PROVIDED_BY_FRAMEWORK` | `PACKAGE` | (1.4.0) The `PackageReference` line. Value: `{id} {from}: provided by {shared framework} {target}` |
| `TARGET_FRAMEWORK_BELOW_ENGAGEMENT_TARGET` | `CONFIG_ELEMENT` | (1.4.0) The line declaring the target framework — the project file, else the nearest `Directory.Build.props` that declares one. Value: `{from} -> {to}`. A .NETCoreApp project only |

Register them in the signal registry with this step declared as their producer. Bump the
registry version in the same change, per the established rule.

### D2. Catalog items

Generic, parameterised by package — **not** one item per library, which would turn the
catalog into a package index.

| Item | Scope | Detects on | Occurrence |
|---|---|---|---|
| `package-upgrade-safe` | occurrence | `PACKAGE_UPGRADE_SAFE` | One per project per package |
| `package-upgrade-breaking` | occurrence | `PACKAGE_UPGRADE_BREAKING` | One per affected file |
| `package-replacement-required` | occurrence | `PACKAGE_NO_COMPATIBLE_VERSION` or `PACKAGE_DEPRECATED` | One per project per package |
| `package-vulnerable` | occurrence | `PACKAGE_VULNERABLE` | One per project per package |
| `package-not-approved` | occurrence | `PACKAGE_NOT_IN_CLIENT_FEED` | One per project per package |

`occurrence_source` groups by `source_path_and_value`, so two packages needing upgrade in
the same project file are two occurrences.

**Ordering constraint:** `package-upgrade-safe` and `package-upgrade-breaking` for the same
package must run as one unit — bump the version, then fix call sites. Record in both items
and in the docs/28 conversion-ordering section.

**`package-replacement-required` needs a client decision.** An abandoned or deprecated
library is a replacement, not an upgrade, and which replacement to adopt is a genuine
choice. Its resolutions present the options, with the publisher's suggested replacement as
the default where one exists.

### D3. Conversion

A natural fit for `invocation.type: copilot` — the Copilot upgrade agent already bumps
packages and fixes common breaking changes — with platform approaches for the cases it does
not handle. Not built in this step; approaches arrive with `application-scope-conversion`
and `occurrence-scope-conversion`.

---

## Part E — Advisory explanation (the S sub-task)

For `upgrade_breaking` packages, optionally summarise the change from release notes and
migration guides:

> `JsonConvert.DefaultSettings` is replaced by `JsonSerializerOptions`. Migration pattern:…

- **Advisory only.** It explains; it never decides an outcome, version or call site
- the deterministic API diff is the authority, and the summary is shown beside it
- failure to produce a summary never fails the step
- sends package names, versions and the diffed member names — **no source code**
- `naming_source` style provenance recorded, with the model version
- disabled by default; `enable_change_explanation` turns it on

---

## Part F — Data model

### `package_assessments`

One row per project per direct package: `id` (derived, stable), `repository_id`,
`project_id`, `package_id`, `current_version`, `recommended_version`, `outcome`,
`classification_method`, `deprecated`, `deprecation_replacement`, `vulnerable`,
`vulnerability_max_severity`, `vulnerabilities_resolved_by_upgrade`,
`not_in_client_feed`, `latest_public_version`, `feed_source`, `feed_name`, `confidence`,
`breaking_members` JSONB, `call_sites` JSONB, `step_execution_id`, `assessed_at`.

### `package_lookup_cache`

`feed_url_normalised`, `package_id`, `versions` JSONB, `metadata` JSONB, `fetched_at`, `lookup_rule` (since migration
`b5d2e8f4a1c7`: the rule the answer was asked under; see "Unlisted versions" below).
Primary key `(feed_url_normalised, package_id)`.

### Artifact

`dependency-assessment@1.0.0`, per project, packages sorted by id. Deterministic against
the cache. Summary per project: count by outcome, count flagged deprecated, vulnerable and
not-approved.

---

## Part G — UI

A **Dependencies** section on the repository page. Packages in a table — current version,
recommended version, outcome badge, flags — with `no_compatible_version` and `vulnerable`
sorted first. Breaking packages expand to the changed members and their call sites, each
linking to source. Where `not_in_client_feed` is set, both versions show side by side.

The artifactory that answered is visible per package, so it is always clear whether a result came
from the client's Artifactory or the nuget.org fallback.

---

## Part H — Not in this step

- **Estate view.** *"Newtonsoft.Json 12 is used in 40 repositories"* aggregates across the
  engagement and belongs with `dependency-and-context-map`'s consolidation, alongside the endpoint register
- **Transitive vulnerability remediation** beyond reporting — fixing a transitive package
  is a package-reference change best made once the direct upgrades land
- **Non-NuGet dependencies** — npm for the parked React work, vendored DLLs referenced by
  `HintPath`. A `HintPath` reference to a vendored DLL is worth flagging as `unknown`, since
  it has no artifactory to query

---

## Acceptance criteria

- [ ] Step inserted between `outbound-invocation-inventory` and `item-detection`; later steps renumbered with slugs unchanged;
      both job definitions updated and valid
- [ ] Registered as a signal producer; its signals in the registry; registry version bumped
- [ ] With a `NuGet.config` declaring sources, those artifactories answer and `feed_source` is
      `client_feed`
- [ ] With no `NuGet.config`, nuget.org answers and `feed_source` is `nuget_org_fallback`
- [ ] `<clear/>` is honoured: a package a private artifactory holds is never answered by nuget.org; one on none of them is (1.12.0)
- [ ] A package on no private artifactory but on nuget.org is `nuget_org_fallback` with no `not_in_client_feed`; on neither, `unknown` / `not_on_feed`; with an artifactory failing, `unknown`, never the fallback
- [ ] A version present publicly but absent from the private artifactory sets
      `not_in_client_feed` with both versions
- [ ] An unreachable artifactory yields `unknown` with a reason, never a substituted answer
- [ ] Recommended version is the latest supporting the target framework, not merely latest
- [ ] Deprecated and vulnerable are flags that co-occur with any outcome
- [ ] API diff overrides the semver heuristic in both directions, and
      `classification_method` records which applied
- [ ] Breaking packages record affected call sites
- [ ] The five generic catalog items exist and detect via item-detection with no special
      handling; occurrences appear in the work list
- [ ] No artifactory credential is persisted; artifactory URLs are normalised
- [ ] `git status` is clean in every scanned repository; nothing is restored in place
- [ ] Two runs against the same lookup cache produce identical artifacts; cache time is in
      metadata
- [ ] The advisory explanation, when enabled, never alters an outcome and sends no source

---

## As implemented (`dependency-assessment`, scanner 1.2.0, artifact `dependency-assessment@1.2.0`)

**packages.config is read.** `solution-discovery` records each entry of a project's packages.config as a direct
package (`declaration_source: packages_config`), and this step assesses it like any PackageReference, finding its line
in packages.config (`versionSource: packages_config`). `dependency-hierarchy` reads these through this step's
artifact and draws them as packages.config edges (`37-DEPENDENCY-HIERARCHY.md` Part A).

Code: `steps/step-003-fingerprinting/src/Fingerprinting.Dependencies` (pipeline) and
`Fingerprinting.Dependencies.Cli` (`DependencyAssessment.Cli.exe`), sharing
`Fingerprinting.Analysis` and `Fingerprinting.StepHost` with `application-fingerprinting`,
`entry-point-inventory` and `outbound-invocation-inventory`. Tests in
`tests/Fingerprinting.Dependencies.Tests`, offline: artifactories are local folders of packages built
in the test, their assemblies compiled with Roslyn. NuGet's own libraries do the artifactory work:
`NuGet.Protocol` and `NuGet.Credentials` 7.9.0.

**Which artifactory is the client's (B2).** NuGet resolves the sources for each project
(`Settings.LoadDefaultSettings` from the project directory, so `<clear/>` and the declared
order are NuGet's own): the `NuGet.config` files inside the repository, then those in the
folders above it up to the drive root, then the user's (`%APPDATA%\NuGet\NuGet.Config` and
`%APPDATA%\NuGet\config\*.config`), then the machine's — what `dotnet restore` reads. Each
artifactory records where it is declared: `repository`, `parent`, `user` or `machine` (`parent`
from 1.6.0). A source is a **private artifactory** when it is not nuget.org — wherever it is
declared — except a *local folder* declared only at machine level: that is tooling, not a
private artifactory — Visual Studio's machine-wide "Microsoft Visual Studio Offline Packages" is the
case on every developer machine — and is recorded with role `ignored`. (Before 1.6.0 a
local folder declared at user level was ignored too; dotnet restore uses it, so it is a
private artifactory now.) Credentials are NuGet's: `packageSourceCredentials`, the
`NuGetPackageSourceCredentials_<name>` environment variable, or a credential provider, held
in memory for the run and never recorded. With private artifactories,
every one must answer: an unreachable one makes the package `unknown` (B7), and nuget.org is
consulted for the B3 comparison, and, from 1.12.0, answers a package none of them holds. With none, nuget.org answers as
`nuget_org_fallback`.

**Versions.** `solution-discovery`'s version text, with central package management resolved from the
nearest `Directory.Packages.props`, and `$(Property)` versions expanded from unconditional
literal properties in the project file and the `Directory.Packages.props` /
`Directory.Build.props` files up to the repository root (nearer wins). A version that still
cannot be read is `unknown` with the reason. The project's **current framework** comes from
`solution-discovery` only — including a framework set in `Directory.Build.props` or
`Directory.Packages.props` (solution-project-inventory 2.1.0, `target_framework_source`) —
so `dependency-assessment` and item detection see one answer for the same project.

**Compatibility.** A version supports the target when a dependency group is compatible with
it; when the groups say no, the newest version's own lib/ref folders get a second opinion,
since an MSBuild-targets package can declare a net472 group and still install anywhere.

**Package kind (1.1.0).** `runtime | build | tools | analyzer | content`, from the package's
own files: real `.dll`s under `lib/` or `ref/` (not `_._` placeholders) make it runtime;
otherwise analyzers, then build (`build/`, `buildTransitive/`, `buildMultiTargeting/`), then
tools, then content (`content/`, `contentFiles/`, `staticwebassets/`). A package with no
assets is runtime if it has dependencies, build if not. **Only a runtime package can be
`upgrade_breaking` by its own assemblies.** A build, tools or analyzer package with a newer
compatible version is `upgrade_safe` with `classification_method: package_kind`, whatever the
version jump — unless the API it carries breaks (1.2.0, below). A content package (bootstrap,
jQuery) is also `upgrade_safe`, but a major jump sets `content_breaking_possible`: markup and
CSS may break, which the call-site model cannot see.

**Transitive API (1.2.0).** An upgrade can break the code through a package it pulls in: the
code calls into that package directly, and the upgrade moves it. The two versions' nuspec
dependency groups (nearest the current and the target framework) are compared, and a
dependency on both sides whose minimum moves **across a major version** is diffed too — the
lowest version each side resolves to, exactly as the package itself is diffed — and its
changes join the package's own in the call-site search. A **meta-package** (no assemblies of
its own: a props file and dependencies, Swashbuckle.AspNetCore) is diffed through what carries
its API: every dependency whose version moves at all, and one level further where that
dependency is itself without assemblies. The walk goes three levels deep at most. So
Swashbuckle 10, which pulls Microsoft.OpenApi from 1.x to 2.x and changes `ISchemaFilter`,
classifies `upgrade_breaking` with the call sites in `PublicApi`, for the meta-package and for
`Swashbuckle.AspNetCore.Annotations` alike; the reasons name every dependency diffed. A
package of a kind other than runtime can now be `upgrade_breaking`, but only through an API
diff with a call site, never by semver — artifact 1.2.0 relaxes 1.1.0's rule to exactly that,
and is otherwise the same shape.

**Dependencies recorded (1.2.0).** Each version's nuspec dependency groups — framework, and
each dependency's id and version range — go into the lookup cache entry
(`package_lookup_cache.metadata[version].dependencies`), from the artifactory metadata NuGet.Protocol
already fetches; an entry cached earlier is filled from the package's own nuspec. Both ends of
every assessed upgrade are recorded whatever the cache's age. The conversion planner orders
and groups package units by them (34-CONVERSION-ARCHITECTURE.md, As built).

**Safe versus breaking (C4).** For a runtime package: semver presumes, the API diff
overrides. The diff reads the current version's lib (or ref) group nearest the project's
framework — the target's when the framework is unknown — against the recommended version's
group nearest the target, with System.Reflection.Metadata. Source compatibility is the test,
since callers are recompiled: a removed override (calls bind to the base) and an added
optional parameter are not changes. Call sites are matched by syntax, guarded by the type's
namespace and argument count.

**Call-site certainty (1.1.0).** A call site is `ambiguous` when an *unchanged* overload of
the same name accepts the same number of arguments — `Assert.AreEqual(a, b)` when MSTest 4
removed the `IEquatable<T>` overload but kept the generic one — and `confirmed` otherwise.
Ambiguous sites carry confidence 0.4, confirmed 0.7. `breaking_evidence` says what an
`upgrade_breaking` outcome rests on: `confirmed_call_sites`,
`ambiguous_call_sites_only` (the outcome reason starts "possibly breaking"), or
`semver_presumed`.

**Version drift (1.1.0).** A package id referenced at more than one version across the
repository's projects sets `version_drift` on each reference and counts once in
`summary.versionDriftCount`. The Dependencies view groups references by package and version
and shows drifting versions together under the package.

**Determinism and the cache (B6).** The lookup cache (`package_lookup_cache` in the engine,
a JSON file standalone) holds each artifactory's answer, and also what was read from packages
(lib/ref frameworks, package kind), so a rerun against the same cache reads nothing new. No
fetch time appears in the artifact; `lookup_cache_snapshot_at` is in the step output's
metadata. Packages are downloaded to `%LOCALAPPDATA%\ModernizationPlatform\dependency-cache`
and restores for transitive resolution run in a scratch copy under `%TEMP%`, never in the
repository.

**Items (D2).** `package-replacement-required` matches either signal and locates
occurrences from both with `occurrence_source.also` (28-ITEM-AND-CONVERSION-MODEL.md Part E),
so a package that is both deprecated and without a compatible version is one occurrence.

## As implemented — scanner 1.4.0, artifact `dependency-assessment@1.4.0`

AccountsApi referenced `Microsoft.AspNetCore.Server.Kestrel` 2.x from a net10.0 web project. 1.3.0
called it `upgrade_breaking`: a newer version exists. It is a removal: ASP.NET Core 3.0 moved Kestrel
into the shared framework.

**Shared frameworks.** `schemas/shared-frameworks-1.0.0.json` lists, per target framework (net5.0 to
net10.0), the packages each shared framework carries and at which version — the SDK's own
`PackageOverrides.txt` from each targeting pack (`Microsoft.NETCore.App.Ref`,
`Microsoft.AspNetCore.App.Ref`), generated by `schemas/make_shared_frameworks_1_0_0.py`.
`SharedFrameworks.UsedBy` decides which frameworks a project uses: `Microsoft.NETCore.App` always;
`Microsoft.AspNetCore.App` for a Web or Razor SDK project or one with a `FrameworkReference` to it. A
direct reference to a package one of them carries, at a version no higher than the carried one, is
outcome `framework_provided` with signal `PACKAGE_PROVIDED_BY_FRAMEWORK`, decided before any artifactory
lookup. A class library's `Microsoft.AspNetCore.*` package stays an upgrade: the library does not
use the shared framework.

**Retarget.** A .NETCoreApp project below the engagement's target framework emits
`TARGET_FRAMEWORK_BELOW_ENGAGEMENT_TARGET`, located where the framework is declared, so
`target-framework-retarget` (anticipated since registry 1.4.0) is ready.

The backend outcome constraint gains `framework_provided` (migration `e8b1c4d6a273`); the
Dependencies view labels it "remove: provided by framework". Item `package-provided-by-framework`
removes the reference (impact: the project file and the version declaration).

## Large repositories (release 5: dependency-assessment 1.7.0)

Projects one at a time, as before (the time goes on package lookups, which the lookup cache shares, and a private artifactory should not see in bursts), each within `project_seconds`, over which it is recorded `NOT_CHECKED`; finished projects are kept so a rerun continues from there. A transitive restore over its limit ends with everything it started, and both its output pipes are read. Artifact unchanged. Every step reports progress, writes a timing profile, keeps to its time and stall limits and ends its whole process tree when stopped: `11-STEP-CONTRACT.md`, "Time limits, progress and stopping". The registration's fixed `timeout_seconds` is gone.

## Package access (artifact 1.7.0, scanner 1.8.0)

Why a package is `unknown`, as a code, with the artifactories involved: B7 above and `38-PACKAGE-ACCESS.md`. The output
schema is `schemas/dependency-assessment-1.7.0.schema.json`, derived from 1.6.0 by
`schemas/make_dependency_schema_1_7_0.py`: three optional properties on a package, written only for an `unknown`
outcome (`unknownCause`, `failedFeeds`, `consultedFeeds`). `outcome_reason` text is unchanged. A failed lookup is not
cached, so a rescan after a login asks the artifactory again; a `not_on_feed` answer is cached for the 24-hour lookup TTL.

## Engagement artifactories in the output (artifact 1.8.0, scanner 1.9.0)

A feed listed on the engagement's Artifactory tab that no `NuGet.config` declares (`39-ARTIFACTORY.md`) is recorded in
a project's `feeds` with `declaredIn: "engagement"`. Artifact 1.7.0 allowed only `repository`, `parent`, `user`,
`machine` and `default`, so every scan of an engagement that listed an artifactory wrote output its own schema refused,
and the step failed when it stored it. The output schema is `schemas/dependency-assessment-1.8.0.schema.json`, derived
from 1.7.0 by `schemas/make_dependency_schema_1_8_0.py`; nothing else changed. 1.7.0 stays as written.

The step validates its output against the schema of the version it declares (`DependencyAssessmentArtifact.Version`),
so the two cannot drift apart again, and a test runs the real pipeline with an engagement artifactory served by a local
stand-in and validates the whole artifact against that file (`ArtifactoryLoginTests`). Every version from 1.1.0 on now
has a generator: 1.6.0, written by hand, gained `make_dependency_schema_1_6_0.py`, which reproduces it exactly.
(`make_dependency_schema.py` is 1.1.0's generator and rightly has no `parent`.)

The UI names every origin in words (`frontend/src/pages/workflow/artifacts/feedOrigin.ts`): `engagement` reads "the
engagement's Artifactory tab". `dependency-hierarchy` records a package's feed by name and URL only, so its output is
unchanged.

## nuget.org answers a package on no private artifactory (scanner 1.12.0, artifact 1.9.0 unchanged)

Before 1.12.0 a package on nuget.org but on none of the private artifactories came back `unknown`, `not_on_feed`:
nuget.org was asked only for the B3 comparison. Since 1.12.0 `AssessPackageAsync` assesses it against nuget.org when
no private artifactory holds it, every one answered, and nuget.org lists a version (B2, "The nuget.org fallback").
The result carries `feedSource: "nuget_org_fallback"`, `feedName: "nuget.org"`, no `notInClientFeed`, and a
`listingNote` "not on <artifactories tried>; answered by nuget.org". Also in 1.12.0, `feedSource` follows the feed that
answered: a package answered by a nuget.org the configuration declares beside a private artifactory is
`nuget_org_fallback`, not `client_feed`; the estate map's "client feed" edges follow it. No new field or value, so the artifact stays
1.9.0 and the scanner and the step registration are 1.12.0. A rescan applies it. The summary already counts it
under `nuget_org_fallback` ("public artifactory (nuget.org) ×N"), the "not in private artifactory" chip is not shown
for it, and the package's reasons print the note as "Artifactory: …" (the unlisted notes keep "Unlisted: …").

## Unlisted versions (artifact 1.9.0, scanner 1.10.0)

NuGet's unlisting only hides a version from search: it still restores by exact version. Before 1.10.0 the lookup asked
for listed versions only (`includeUnlisted: false`), so a package whose versions were all unlisted looked empty, and a
project referencing an unlisted version that exists was reported `unknown`, `not_on_feed`. Since 1.10.0 the lookup asks
for every version and records for each whether it is listed (`CachedVersion.Listed`). A v3 registration says so in its
`listed` property; a v2 feed's answer is read by its published date, where 1900-01-01 means unlisted
(`V2FeedPackageInfo.IsListed`). Then:

- **The referenced version exists, listed or unlisted:** the package is resolved as any other. When the version in use
  is unlisted, the package carries a short `listingNote` ("1.2.0 is unlisted on 'private': hidden from search, it still
  restores by exact version"), never an `unknownCause`.
- **Compatibility is judged from every version that exists.** `no_compatible_version` means no version, listed or not,
  supports the target.
- **A proposal is a listed version** (the recommended version, the newest version free of deprecation, a retired
  package's replacement version, and a dependency's minimum when the API of what an upgrade carries is diffed). The
  version in use counts too, whatever its listing. An unlisted version is proposed only when no listed one fits, and the
  `listingNote` says so ("no listed version supports net10.0 at or above 1.0.0: 1.5.0 is unlisted on 'private'").
  `latestVersion` is the newest listed version, or the newest unlisted one when none is listed.
- **`only_unlisted`:** only when the referenced version does not exist and every version the authority artifactories
  hold is unlisted. The package is `unknown` with `unknownCause: "only_unlisted"` and `unlistedFeeds`, each artifactory
  holding it with every version it holds, newest first. The reason names the artifactories and the versions (the first
  ten per artifactory, then "and N more"), and says to reference one of them or publish the referenced version.
- **`summary.feedListing`**, once per scan: per authority artifactory that answered, the declared packages it holds
  (`packagesAnswered`), how many of them only as unlisted versions (`packagesOnlyUnlisted`), and the versions answered
  and unlisted. Each package is counted once however many projects reference it. When at least 90% of at least 10
  versions are unlisted, `mostlyUnlisted` is true and `note` says plainly that this usually means how the artifactory
  reports dates (an unlisted version is one published 1900-01-01), not that the packages were unlisted on purpose; the
  scan treats them as present. A project carried over from an interrupted run (release 5's checkpoints) is not counted
  again.
- **The `not_on_feed` reason** suggests the Artifactory tab ("To look it up, add its artifactory URL in the Artifactory
  tab, then rescan.") only when the engagement lists no artifactory, or a consulted artifactory failed. With one listed
  and every one answering, another URL is not the likely fix. The repository page follows the same rule.

**The lookup cache keeps no answer from the old rule.** Each entry records the rule it was asked under
(`CacheEntry.Rule`, column `package_lookup_cache.lookup_rule`; `PackageLookup.AnswerRule` is 2). Every row written
before has rule 1 (the migration's default), and a lookup asks it again whatever its age, so the first rescan after the
upgrade asks every artifactory once more. A lookup made offline (`lookup_offline`, an experiment's frozen snapshot)
uses a row whatever its rule: a frozen snapshot answers as it was frozen. A standalone run's JSON cache reads an entry
without a rule as rule 1.

`dependency-hierarchy` shares the lookup (scanner 1.1.0, artifact unchanged): an artifactory that holds a package only
unlisted answers for it, so its origin is decided as for any other, and a range resolves to its lowest listed version,
else its lowest unlisted one.

The output schema is `schemas/dependency-assessment-1.9.0.schema.json`, derived from 1.8.0 by
`schemas/make_dependency_schema_1_9_0.py`. 1.8.0 stays as written. `UnlistedVersionsTests` runs the real pipeline
against a local stand-in artifactory that serves listed and unlisted versions and validates each whole artifact against
the schema file of the version it declares.

UI: the repository page's Dependencies tab and the execution's artifact viewer add the listing note to a package's
reasons, name the unlisted versions for `only_unlisted`, and show the feed listing under the artifactories, with the
note in amber for an artifactory that reports nearly everything unlisted.
