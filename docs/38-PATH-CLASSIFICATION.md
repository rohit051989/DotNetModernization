# 38 — Hardcoded path analysis

A .NET application hosted on Windows reaches files, shares, devices and remote stores through paths written into
its code and configuration. Detecting a path is not enough: this analysis finds each path and where the code uses
it (static scanning, rules), then has the **LLM** read the code at those locations and map the path to a category;
the recommendation follows from the category. It is shown on the repository's **Projects & fingerprint** tab. It decides no migration
target: that is later modernization work.

Code: `backend/app/paths/` — `path_categories.json` (the lists), `detect.py` (detection), `usage.py` and `rules.py`
(where it is used), `validate.py` (status and recommendation), `llm.py` (the LLM categorisation), `service.py`
(together). Step
`path-classification`; API `backend/app/routers/paths.py`; UI
`frontend/src/pages/repositories/structure/HardcodedPaths.tsx`.

---

## Part A — Output: seven fields per path

| Field | Example |
|---|---|
| Source File | `src/Accounts.CoreApi/appsettings.json` |
| Detected Path | `C:\Accounts\Content\terms-and-conditions.pdf` |
| Path Type | Windows absolute |
| Category | File Read (the LLM's; "Not categorised yet" until it has run) |
| Actual Usage | PDF content loading (existence check, file read in FileContentMiddleware) |
| Status | FAIL |
| Recommendation | Validate resource packaging and use a configurable or application-relative location. |

The line, key, C# name, uses and the rules' own category and reason are kept in the database for traceability and
comparison, not shown. The status is not shown in the UI.

## Part B — The categories JSON

`backend/app/paths/path_categories.json` is the one list of path types (25, in five families), categories (**12**,
each with its description and recommendation), statuses and `pending` ("Not categorised yet", not a category). The
LLM skill (its category table is generated from the descriptions), its answer check, validation, the API and the UI
all read it. Changing the list is a change to this file only.

As the meeting set out, a category is **what the application does with the path** (short names such as "Log", "File Read"); **how the
path is written** (a drive letter, a UNC share, `ftp://`, `file://`) is its path type, never its category. File
reading and file writing are separate categories.

| Category (id) | What the code does with the path | Options (**default** first) |
|---|---|---|
| Certificate (`CERTIFICATE`) | Loads a certificate or private key from it | **Load from a secret store** |
| Secret (`SECRET_LOCATION`) | Reads secrets (passwords, keys, tokens) from it: a vault or secret loader's directory | **Load from a secret store** |
| Configuration (`CONFIGURATION`) | Reads a settings file as its own configuration | **Externalize to configuration** · Package with the application |
| Log (`LOGGING`) | Writes logs there (a file logger, a .log file, the IIS stdout log) | **Log to the container's console** · Mount network storage |
| File Read (`FILE_READ`) | Only reads files: documents, content, templates, input | **Mount network storage** · Use object / blob storage |
| File Write (`FILE_WRITE`) | Writes, creates, copies, moves or deletes its own data files | **Mount network storage** · Use object / blob storage |
| File Exchange (`FILE_EXCHANGE`) | Exchanges files with another system: a drop folder, a remote endpoint | **Mount network storage** · Use object / blob storage · Transfer over FTP / SFTP |
| Temporary (`TEMPORARY`) | Keeps temporary files it creates and discards | No decision needed (`Path.GetTempPath()`, /tmp) |
| Library / Assembly (`LIBRARY`) | Loads a library or assembly at run time (not documentation or content) | **Package with the application** |
| Executable (`EXECUTABLE`) | Starts a program, or a host starts it (IIS processPath) | **Package with the application** |
| Application Run-time (`APP_RUNTIME`) | Its own folders resolved at run time (ContentRootPath, AppContext.BaseDirectory) | No decision needed |

The previous categories map to these (migration `d2f6b8c4e1a9`): Static Content → File Read, Data Storage → File
Write, Network / Shared → File Exchange, Executable / Runtime → Executable, or Application Run-time for a path
resolved at run time.

The rules (Part D) still run, but their category is kept aside (`rule_category`) for comparison only; the category
shown is the LLM's (Part F), with **the LLM's reason for it** on hover.

## Part C — Detection: the existing scanner, then additional patterns (`app.paths.service`, `app.paths.detect`)

1. **The existing scanner first.** application-fingerprinting's `WINDOWS_PATH_LITERAL` and `UNC_PATH_LITERAL`
   signals: each path with its file, line and key, as the platform already detects them.
2. **Additional patterns only where required** (`detect.py`), added for what the scanner does not find, and never a
   second time for a path the scanner found (same file, line and value):
   - path forms: drive-relative, relative, `\\?\` and volume GUID, administrative shares, WebDAV, `~/`,
     `%VARIABLE%\…`, file/FTP/SFTP/HTTP/cloud URIs, named pipes, devices, reserved device names in file calls;
   - .NET run-time paths: `ContentRootPath`, `WebRootPath`, `AppContext.BaseDirectory`,
     `Environment.GetFolderPath(SpecialFolder…)`, `Server.MapPath`, `Path.GetTempPath()`;
   - files the scanner does not read: `launchSettings.json`, `log4net.config` and other `*.config`.

   Precedence: URI schemes; `\\.\` and `\\?\` before UNC; WebDAV and administrative shares before plain UNC; `C:\`
   apart from `C:folder`; `%VARIABLE%`; `~/`; relative paths last. Not paths: an API endpoint URL, a malformed URI, a
   regular expression, an MSMQ queue name, `DOMAIN\user`. `nuget.config` and `packages.config` are not scanned.

Static: no path is opened and no share, server or URL is contacted. A value under a secret key or shaped like a
connection string or credential is never read; URIs are shown without user name, password or query string.

## Part D — Where each path is used (`app.paths.usage`, `app.paths.rules`)

For each path: where it is declared, the configuration property or C# name holding it, where it is referenced, and
the **element** at each reference (its class and method, or the class alone at class level), referenced
(through an options class bound to its section, a constant, one local-variable hop), which calls consume it and in
which class, and whether it is read, written, loaded as a certificate or library, or executed. **Actual Usage**
states that in words, every usage listed: "PDF content loading (existence check, file read in
FileContentMiddleware)".

These use locations are what the LLM is given to start from (Part F); Actual Usage is shown until the LLM has run,
then the LLM's replaces it. The rules' category (from that usage first, then key or name words, then path syntax and
file type) is recorded in `rule_category` for comparison only.

## Part E — Validation: PASS / FAIL / REVIEW (`app.paths.validate`)

Fixed rules, separate from classification:

1. **REVIEW** when the category is REVIEW, or the path is not categorised yet (recommendation: run the LLM step).
2. **FAIL** for a certificate location not resolved at run time (secure configuration).
3. **PASS** for a path resolved at run time (`ContentRootPath`, `AppContext.BaseDirectory`, `Path.GetTempPath`,
   `Environment.GetFolderPath`, `%VARIABLE%`, `Server.MapPath`, `~/`) or relative to the application.
4. **FAIL** otherwise: a hardcoded drive, user, network, URI or device location.

Recommendation: a FAIL's is its category's; a PASS's says no change is needed but the location must exist in the
target environment; a REVIEW's asks to confirm the purpose.

## Part F — The LLM category mapping: a workflow step that waits for the agent's answers

The **LLM decides each path's category**, from the code: static scanning finds the paths and where they are used,
but not what a path built up across variables, configuration bindings and concatenation is for. Until the LLM's
answer is read, a path is **"Not categorised yet"** (`PENDING`, method `pending`, status REVIEW). Target given to it:
**.NET 10, running on Linux in Docker containers**.

**The platform never calls an LLM itself** (27 Nov and 1 Dec reviews): it prepares a prompt and a runbook; a person
runs them in **GitHub Copilot** (VS Code, Agent mode) or **Claude Code**; the agent writes `answers.json`; the
platform reads it. This is a **workflow step**, `path-category-llm`, lifecycle step 12 (17-LIFECYCLE-STEPS.md v2.8):
after test coverage (11) and before impact analysis (13); path-classification is step 8, in the same execution: the step creates the runbook and the execution **waits** there
(status `WAITING`) until the answers are imported, or until its wait runs out (`wait_days` in the job definition,
default 3; `LLM_MAPPING_WAIT_DAYS`): then the step completes with an empty output and the execution continues
without the categories. Step input and output are recorded like any step's (`inputs_resolved`, the
`path-category-mapping` artifact).

### The flow

```
Rescan → phase0-repository-discovery (one execution)
  step path-classification      app/paths/service.py classify_repository(): paths, types, usages; every path PENDING
  ...
  step test-coverage-assessment
  step path-category-llm        app/steps/path_category_llm.py run()
       earlier answers.json moved to RUNS_DIR/hardcoded-path-testing/<repository>/previous/
       app/paths/llm.py copy_code(): a fresh copy of the repository's code (no .git, bin, obj...) in the run folder:
           RUNS_DIR/hardcoded-path-testing/<repository>/<code folder>/      (RUNS_DIR from backend/.env)
       app/paths/llm.py prepare(force) → the pack, inside that copy:
           .github/skills/... and .claude/skills/hardcoded-path-category/SKILL.md
           .hardcoded-paths/  evidence.json (packId)  PROMPT.txt  RUNBOOK-github-copilot.md / RUNBOOK-claude-code.md
       → exit WAITING: step and execution WAITING, not ended
        ↓
Workflow → the execution → step "LLM category mapping": the runbook and prompt, [Copy], Check for answers  (a person)
        ↓
The person opens the copied code folder only (VS Code: Open Folder; Claude Code: cd there, claude) and pastes the prompt
GitHub Copilot or Claude Code reads .hardcoded-paths/evidence.json and the code → writes .hardcoded-paths/answers.json
        ↓
app/workflow/waiting.py (every minute, WAITING_POLL_SECONDS) → the step's poll()
  app/paths/llm.py sync() → import_answers() → check()  strict: refused whole on any problem, nothing recorded
  every path answered → step COMPLETED (artifact path-category-mapping) → the SAME execution continues
  wait_days passed     → step COMPLETED, empty output → the same execution continues
        ↓
step impact-analysis ... conversion-preparation
```

### Where the LLM works (2 Dec review)

- **Never the client's repository.** The repository may have been ingested by someone else, and is never changed: the
  step copies its code into the run folder, `RUNS_DIR/hardcoded-path-testing/<repository>/<code folder>/`, as conversion
  works in its own copy. Every scan makes a fresh copy. Only the platform's own copy (it holds
  `.hardcoded-paths/source.json`) is ever replaced; any other folder there, or the repository itself, is refused.
- **The code folder only, no workspace.** The person opens that one folder: in VS Code (File > Open Folder) for GitHub
  Copilot, or `cd` there and `claude` for Claude Code. No `.code-workspace`: no VS Code needed for Claude Code, and no
  other folder adds context the LLM does not need.
- **No fixed path in the prompt.** Every location the prompt names (`.hardcoded-paths/evidence.json`, each code file,
  `.hardcoded-paths/answers.json`) is relative to the folder opened; the folder itself comes from `RUNS_DIR` in
  `backend/.env`. The runbook shows the person that folder.

### Guards

| Guard | What |
|---|---|
| Every path, every scan | The pack asks about every path **used in the code** (the only ones shown). A rescan starts from scratch: every path is asked again, and an earlier answers file is moved aside, never read. A new run stops the repository's earlier run still waiting. |
| Pack id | `evidence.json` carries `packId`, a hash of the paths it asks about; the answers must carry the same. Answers to an earlier prompt (the paths changed since) are refused: copy the new prompt. The pack is rewritten only when the waiting paths change, so a person part-way through a run keeps a valid prompt. |
| Who answered | The answers name the `engine` (`github-copilot` or `claude-code`) and the `model`; each import is recorded in `usage.json` (`imports`: pack, engine, model, time, paths, output tokens, the file's hash). |
| Engines allowed | The pack is prepared only when the engagement's engine allowlist names GitHub Copilot or Claude Code (`python -m app.engine.allowlist`); a runbook is written for each one allowed. |

### The answers file

`answers.json`, JSON only: `{"packId", "engine", "model", "answers": [{path, file, category, categoryReason,
actualUsage, finding, explanation, recommendedAction, recommendedTargetDecision, targetDecisionReason}]}`. The check
refuses the **whole file** on any problem: the pack id; the engine and model; one answer per path asked about,
matched by file and path; exactly those fields; the category one of the JSON's ids (or names); the recommended target
decision one of those its category allows; text not empty and at most 300 / 200 / 200 / 1000 / 600 / 300 characters.
It records the category, its reason (`llm_category_reason`) and actual usage (method `llm`), the finding, explanation
and recommended action, the **recommended target decision** and its reason (`llm_target_decision`,
`llm_target_decision_reason`), and re-runs validation. A rescan clears it: the LLM step asks again.

By hand, the same: `python -m app.paths.llm export --repository <id> --out <folder>` and `python -m app.paths.llm
import --repository <id> --answers <folder>/answers.json`.

What the skill tells the agent:

| Point | In the skill |
|---|---|
| Read the code | Open each location in the `repository` folder; follow variables, `Path.Combine` / concatenation, options classes and keys, callers and file calls. The code hint is only a hint. |
| Context over names | A folder or file name is a hint, not proof; a category is never how the path is written (drive, UNC, FTP, `file://`). |
| One category per path | The main purpose; other uses named in the explanation; REVIEW only when the code does not show the purpose, saying what to investigate. |
| Target compatibility | No drive letters, UNC shares, user profiles, registry or IIS on Linux containers; case-sensitive paths; shares mounted or replaced; endpoints reachable. |
| Not every path must change | **Retain**, with the reason, for a remote endpoint, a run-time or relative path, or one used only by tests or tools. |
| Recommended target decision | One of the decision item's resolutions (listed in the skill from the catalog, with what each does), and why. A recommendation: a person decides (Part I). |
| Read only, no status | No file in the repository is changed; no PASS / FAIL / REVIEW in the answer. |

**Token usage** (`usage.json` in the export folder):

| Source | What | How |
|---|---|---|
| A. The platform's estimate | Input: evidence, skill, prompt and the files at the code locations; output: the answer. 4 characters to a token. | Written by export and import, and printed. Files Copilot opens beyond the locations are not counted. |
| B. GitHub | Premium requests used | The person notes the count before and after (GitHub → Settings → Copilot) in `githubPremiumRequests`. |
| C. VS Code | The chat session's tokens | The person notes them from Copilot Chat → … → Agent Debug Logs → Summary in `vsCodeSessionTokens`. |

## Part G — The step, data and API

`path-classification` runs in `phase0-repository-discovery` (v24) **before `item-detection`**, deterministic (no
LLM: it leaves every path "Not categorised yet", keeping the LLM's earlier answers), then prepares the LLM pack
(Part F), never failing for it. It replaces the repository's
rows in `hardcoded_paths` and records the scan in `hardcoded_path_scans`. Artifact `path-classification` 1.0.0:
the seven fields per path and the counts.

| Method | Route | Returns |
|---|---|---|
| GET | `/api/path-categories` | The categories JSON |
| GET | `/api/repositories/{id}/hardcoded-paths/summary` | Scanned or not, the engagement, total, count per category and per status |
| GET | `/api/repositories/{id}/hardcoded-paths?q=&offset=&limit=&category=&status=` | The seven fields per path, its `line`, its `targetDecision` and `llmSuggestion` (null if not run), a page at a time |
| GET | `/api/engagements/{id}/path-category-decisions` | Per category: the engagement's decision with status and approver (none until recorded), paths and exceptions, the LLM's recommendations, and the resolutions to choose from |
| PUT | `/api/engagements/{id}/items/{item}/decision?category=…[&path_file=…&path_value=…]` | The usual item decision, for a category or one path |
| PUT | `/api/catalog/items/{id}/categories` | An item's categories (admins) |

## Part H — UI

On **Projects & fingerprint**, under Shared libraries, a **Hardcoded paths** section:
- the count per category (and "N not categorised yet");
- **Target decision per category (this engagement)**, collapsed and display only: per category, the LLM's
  Recommended Target Decision, the engagement's decision with its status and approver, or "Not decided yet"
  (recorded in Catalog → Hardcoded path, Part I);
- a table of **Source file** (a link opening the file at the path's line in the person's editor, like the work
  list's), Detected path, Path type, **File location** (each place the code uses the path, linked, with its class
  and method, `in FileLoggerProvider.Write()`: the locations the LLM is given to read), Category, Actual usage, Recommendation, **Target decision** (the engagement's
  decision for the category, or "Not decided yet") and **LLM
  Suggestion** (Finding, Explanation, Recommended Action, **Recommended Target Decision**, its reason on hover, or "—"), 20 rows
  at a time with the filter box.

Category is the LLM's, or "Not categorised yet" in grey until the LLM step has run. The status is not shown anywhere
in the UI: it stays in the data, the API and the artifact. A repository scanned before this step says "Not scanned
for hardcoded paths yet: rescan the repository".

On **Modernization → Work list**, the **Hardcoded path** item uses the work list's usual format: in Files, each
file (linked) with its paths and lines, each path followed by its category and, for a config value used in code,
"used in" with each code file and its lines, linked (the meeting: config file and code file, "a combined single
hardcoded entry"); in Decision, one line per category of
the row with its decision and status, or "not decided". Display only: decisions are recorded in the catalog
(Part I). The count matches Discovery, where the code locations using each path are listed.

## Part I — One item plus one category is one decision; the work item is this list

**Categories are catalog data.** The categories are the `categories` of the catalog item `hardcoded-windows-path`
("Hardcoded path", the decision item: `decisionItem` in path_categories.json): id, name, description and
recommendation, in display order. They are seeded from catalog_items.yaml, exported and imported with the catalog
(`catalog/items/hardcoded-windows-path.yaml`, `categories:`), kept by the seed baseline like any catalog field (an
edited list is never overwritten by a reseed), shown on **Catalog → item → Categories**, and edited there by admins
(`PUT /api/catalog/items/{id}/categories`; a category with a live decision cannot be removed). The LLM skill, its
answer check, validation and the UI read them from the catalog (`types.refresh`). Any catalog item may have
categories; an item without them is unchanged.

**One item, many decisions.** The item's resolutions are the possible target decisions. An engagement records them in
the usual item decisions (`engagement_decisions`), which carry a `category`, and for an exception `path_file` and
`path_value`: one live decision per engagement + item + category + path. Each goes through the **usual decision
flow**: resolution, candidates, rationale, forcing perspective where a higher-impact option is chosen, approver,
date, status `pending → in_review → approved`, and supersede history. The item's own decision (no category) is
unchanged; impact analysis and derivations read only it, and conversion inputs use it for a path whose category has
no decision yet.

There is **no default**: a category is "Not decided" until the engagement records a decision. **Each category
offers only its relevant options** (its `resolutions` in the catalog; none listed: all of them), as the table above
shows; the decision form shows only those, the API refuses another (`422 RESOLUTION_NOT_FOR_CATEGORY`), and the LLM
recommends only among them. Where there is no choice to make (`decision_needed: false`: Temporary, Application
Run-time) the category shows "No change needed" and takes no decision (`422 NO_DECISION_NEEDED`). The option
"Rewrite to a mounted Linux path" is deprecated: it replaced one fixed path with another.

**Every category with a decision has a default** (`default_resolution`; review of 25 November), its best and
lowest-impact option, listed first: like an ordinary catalog decision, the default applies until a person chooses
another, and the category may offer one or more options. It shows as "· default" with a **Decision** button; the
form pre-selects the default and marks it DEFAULT. A recorded decision (`source: category`) replaces the default
(`source: default`) for every path of the category. Approving checks "lowest impact" among the category's own
options, not the whole item's, so the default needs no forcing perspective. Network storage and object storage are
two decisions: a mounted network volume keeps the code's file calls (low impact, the default for files), object
storage moves them to a client library (medium impact). There is no User and no Review category: the LLM chooses the
closest category and says in its explanation what the code does not show; REVIEW stays only as the rules' and
validation's "unclear". A **path's
target decision** is its own (an exception) when it has one, else its category's.

**Where decisions are recorded: Catalog → Hardcoded path** (the meeting: one catalog item plus one category is one
decision). The item's decision panel lists every category with the LLM's Recommended Target Decision (and on how
many paths), the recorded decision with its status and approver, and **Decision / Change**, which opens the usual
decision form for that category (showing the LLM's recommendation). The Work list and Discovery show the same
decisions, display only. A path's own decision (an exception) is kept by the API and shown where it exists; the UI
does not record one at the moment.

**The work item is this list.** The item's `occurrence_source.paths: hardcoded-paths` makes `item-detection` take
its occurrences from `hardcoded_paths`: one per file and path (`group_by: source_path_and_value`), in the project
holding the file, and the item applies to a project exactly where a path was found (the signals still decide its
readiness). A config value used in code is one path, so one occurrence. A path in no project is not a project's
occurrence. A repository not scanned for hardcoded paths falls back to the signals. The work list shows each
path's category (live, so an LLM import shows at once), its elements and its decision.

**Conversion preparation** (app/engine/inputs/collect.py `_path_decisions`, render.py `_other_decisions`): each
place takes its path's own decision, else its category's; a category with no decision yet keeps the item's decision
(else the catalog default). The resolution with the most places is the instruction's own (its file name and Places);
each other resolution follows in the same instruction as "Places with another decision: <resolution>
(<categories>)", with its guidance and its places; a resolution not decided at all is "Places not decided yet" (left
unchanged); a category that needs no change is listed under "Places that need no change".
