"""scripts/import-client-changes.ps1 on small repositories (docs/VDI-SETUP.md, "Importing a client's changes"): our
repository with a feature the client never received, a client repository that received the platform through
update-platform.ps1 and changed it, on main and on a release branch. Runs both scripts as the guide does, with
Windows PowerShell. The suites the import runs on master are a stand-in here (scripts/run-suites.ps1 in the scratch
repository), passing or failing as each test sets, and saying what it was asked to run. Our delivery scripts are ours
alone (scripts/our-side-only.txt): no delivery leaves them in the client's folder, and the import never takes their
absence there for a deletion."""
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from tests.tiers import slow

SCRIPTS = Path(__file__).resolve().parents[2] / "scripts"
IDENTITY = ["-c", "user.name=t", "-c", "user.email=t@t"]
FOLDER = "mp"
TERM = "zebracorp"        # an invented term standing for a client's name in the deny-list

# The real run-suites.ps1's parameters: the import asks for -Full (every suite) or -Since <commit> -Tier full.
SUITES = """param([switch]$Full, [string]$Since = '', [string]$Tier = 'quick')
if ($env:MP_TEST_SUITES -eq 'fail') { Write-Host 'stand-in suites: FAILED'; exit 1 }
Write-Host "stand-in suites: passed (asked: $(if ($Full -or -not $Since) { 'every suite' } else { "-Since $Since -Tier $Tier" }))"
exit 0
"""
OURS_ALONE = ("update-platform.ps1", "write-platform-source.ps1", "import-client-changes.ps1", "our-side-only.txt")


def git(cwd: Path, *args: str) -> str:
    return subprocess.run(["git", "-C", str(cwd), *IDENTITY, *args], check=True, capture_output=True, text=True).stdout.strip()


def ps(script: Path, *args: str, env: dict | None = None) -> subprocess.CompletedProcess:
    return subprocess.run(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(script), *args],
                          capture_output=True, text=True, encoding="utf-8", errors="replace",
                          env={**os.environ, **(env or {})})


@unittest.skipUnless(sys.platform == "win32", "the scripts are Windows PowerShell")
@slow
class ImportClientChanges(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        # Ours: the scripts, files the client will change, delete and leave alone.
        seed = root / "ours-seed"
        (seed / "scripts").mkdir(parents=True)
        for name in OURS_ALONE:
            shutil.copy2(SCRIPTS / name, seed / "scripts" / name)
        (seed / "scripts" / "run-suites.ps1").write_text(SUITES)
        (seed / "app.txt").write_text("one\ntwo\nthree\n")
        (seed / "gone.txt").write_text("the client deletes this\n")
        (seed / "kept.txt").write_text("nobody changes this\n")
        (seed / ".gitignore").write_text("backend/.env\n")
        git(seed, "init", "-q", "-b", "master"); git(seed, "add", "-A"); git(seed, "commit", "-q", "-m", "ours v1")
        self.ours = root / "ours.git"
        subprocess.run(["git", "clone", "-q", "--bare", str(seed), str(self.ours)], check=True)
        self.work = root / "ours-dev"                       # our working repository
        subprocess.run(["git", "clone", "-q", str(self.ours), str(self.work)], check=True)
        git(self.work, "config", "user.name", "t"); git(self.work, "config", "user.email", "t@t")
        self.source = root / "source"
        subprocess.run(["git", "clone", "-q", str(self.ours), str(self.source)], check=True)
        # The client's repository, on main, with the platform delivered into mp by update-platform.ps1.
        client_seed = root / "client-seed"
        client_seed.mkdir()
        (client_seed / "README.md").write_text("client\n")
        git(client_seed, "init", "-q", "-b", "main"); git(client_seed, "add", "-A"); git(client_seed, "commit", "-q", "-m", "client")
        self.remote = root / "client.git"
        subprocess.run(["git", "init", "-q", "--bare", str(self.remote)], check=True)
        git(client_seed, "push", "-q", str(self.remote), "main")
        git(self.remote, "symbolic-ref", "HEAD", "refs/heads/main")
        self.client = root / "client"
        subprocess.run(["git", "clone", "-q", str(self.remote), str(self.client)], check=True)
        git(self.client, "config", "user.name", "client"); git(self.client, "config", "user.email", "client@client-a.example")
        self.platform = self.client / FOLDER
        self.platform.mkdir()
        self.deliver_and_check()
        self.received = self.record()["commit"]
        # A local .env on the client's machine, ignored by git: never imported.
        (self.platform / "backend").mkdir(exist_ok=True)
        (self.platform / "backend" / ".env").write_text("DB_PASSWORD=local-only-value\n")
        # Our master moves on with a feature the client never received.
        (self.work / "feature.txt").write_text("built for another installation\n")
        git(self.work, "add", "-A"); git(self.work, "commit", "-q", "-m", "ours: a feature for another installation")
        git(self.work, "push", "-q", "origin", "master")
        self.deny = root / "deny-list.txt"                  # outside every repository
        self.deny.write_text(f"# client names and hosts\n{TERM}\n")

    def tearDown(self):
        self.tmp.cleanup()

    def record(self) -> dict:
        return json.loads((self.platform / "PLATFORM_SOURCE.json").read_text(encoding="utf-8"))

    def deliver(self, *extra: str) -> subprocess.CompletedProcess:
        branch = git(self.client, "rev-parse", "--abbrev-ref", "HEAD")
        return ps(self.source / "scripts" / "update-platform.ps1", "-Source", str(self.source), "-Platform",
                  str(self.platform), "-Branch", branch, "-Push", *extra)

    def deliver_and_check(self):
        done = self.deliver()
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)

    def client_commit(self, message: str, files: dict[str, str | None], push: bool = True):
        """Writes (or, for None, deletes) files in the client's platform folder, commits and pushes."""
        for name, text in files.items():
            path = self.platform / name
            if text is None:
                git(self.client, "rm", "-q", "--", f"{FOLDER}/{name}")
            else:
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(text)
        git(self.client, "add", "-A", "--", FOLDER)
        git(self.client, "commit", "-q", "-m", message, "--", FOLDER)
        if push:
            git(self.client, "push", "-q", "-u", "origin", "HEAD")

    def import_(self, *extra: str, suites: str = "pass") -> subprocess.CompletedProcess:
        return ps(self.work / "scripts" / "import-client-changes.ps1", "-Platform", str(self.platform), "-Repository",
                  str(self.work), "-DenyList", str(self.deny), "-Push", *extra, env={"MP_TEST_SUITES": suites})

    def ours_file(self, ref: str, name: str) -> str | None:
        done = subprocess.run(["git", "-C", str(self.ours), "show", f"{ref}:{name}"], capture_output=True, text=True)
        return done.stdout if done.returncode == 0 else None

    def assert_refused(self, done: subprocess.CompletedProcess, *said: str):
        self.assertEqual(done.returncode, 1, done.stdout + done.stderr)
        self.assertIn("Nothing was imported", done.stdout)
        for text in said:
            self.assertIn(text, done.stdout)
        self.assertEqual(git(self.ours, "rev-parse", "master"), self.ours_master)
        self.assertEqual(git(self.work, "rev-parse", "master"), self.ours_master)
        self.assertEqual(git(self.work, "status", "--porcelain"), "")
        self.assertFalse([b for b in git(self.work, "branch", "--list").split() if b.startswith("platform-import")])

    # ---- main into master

    def test_main_merges_exactly_the_clients_changes_into_master_and_our_feature_survives(self):
        self.ours_master_before = git(self.ours, "rev-parse", "master")
        self.client_commit("Client: notes for operators", {"notes.md": "how we run it\n"})
        self.client_commit("Client: tune the app, drop an unused file", {"app.txt": "one\nTWO, tuned\nthree\n", "gone.txt": None})
        head = git(self.client, "rev-parse", "HEAD")
        done = self.import_()
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        self.assertEqual(self.ours_file("master", "app.txt"), "one\nTWO, tuned\nthree\n")
        self.assertEqual(self.ours_file("master", "notes.md"), "how we run it\n")
        self.assertIsNone(self.ours_file("master", "gone.txt"))
        self.assertEqual(self.ours_file("master", "feature.txt"), "built for another installation\n")
        self.assertEqual(self.ours_file("master", "kept.txt"), "nobody changes this\n")
        self.assertIsNone(self.ours_file("master", "PLATFORM_SOURCE.json"))
        self.assertIsNone(self.ours_file("master", "backend/.env"))           # the local .env never comes in
        message = git(self.ours, "log", "-1", "--format=%B", "master")
        self.assertEqual(message.splitlines()[0], "Client: tune the app, drop an unused file")
        self.assertIn("- Client: notes for operators", message)
        self.assertIn(f"Client-Commit: {head}", message)
        self.assertIn("Added (1):\n  notes.md", done.stdout)
        self.assertIn("Changed (1):\n  app.txt", done.stdout)
        self.assertIn("Deleted (1):\n  gone.txt", done.stdout)
        self.assertIn("stand-in suites: passed", done.stdout)
        self.assertIn("Pushed our master", done.stdout)
        # Only the suites the merge can affect: run-suites.ps1 -Since the master the merge started from.
        # The full tier, the slow tests too: the merge may be pushed.
        self.assertIn(f"stand-in suites: passed (asked: -Since {self.ours_master_before} -Tier full)", done.stdout)
        # The client's folder has none of our delivery scripts; ours are all still there, unchanged.
        for name in OURS_ALONE:
            self.assertFalse((self.platform / "scripts" / name).exists(), name)
            self.assertEqual(self.ours_file("master", f"scripts/{name}"), (SCRIPTS / name).read_text(encoding="utf-8"), name)
        self.assertTrue((self.platform / "scripts" / "run-suites.ps1").exists())          # delivered: the client keeps it
        self.assertNotIn("Deleted (1):\n  scripts", done.stdout)
        # Our history is only added to: the feature commit is still an ancestor.
        self.assertIn("ours: a feature for another installation", git(self.ours, "log", "--format=%s", "master"))
        # Again: nothing new.
        self.ours_master = git(self.ours, "rev-parse", "master")
        again = self.import_()
        self.assertEqual(again.returncode, 0, again.stdout)
        self.assertIn("Nothing new to import", again.stdout)
        self.assertEqual(git(self.ours, "rev-parse", "master"), self.ours_master)

    def test_a_conflict_is_won_by_the_client_and_reported(self):
        (self.work / "app.txt").write_text("one\ntwo, ours\nthree\n")
        git(self.work, "commit", "-q", "-am", "ours: change line two"); git(self.work, "push", "-q", "origin", "master")
        self.client_commit("Client: change line two", {"app.txt": "one\ntwo, the client's\nthree\n"})
        done = self.import_()
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        self.assertEqual(self.ours_file("master", "app.txt"), "one\ntwo, the client's\nthree\n")
        self.assertIn("The client's version won where both sides changed the same lines (1):\n  app.txt", done.stdout)
        self.assertIn("the client's version was kept:\n- app.txt", git(self.ours, "log", "-1", "--format=%B", "master"))

    # ---- a release branch

    def test_a_release_branch_is_created_by_the_first_import_and_merged_into_by_the_second(self):
        git(self.client, "switch", "-q", "-c", "release/feature-x")
        self.client_commit("Client: feature x, first part", {"feature-x.txt": "part one\n"})
        done = self.import_()
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        self.assertIn("Target: our release/feature-x (new", done.stdout)
        self.assertNotIn("stand-in suites", done.stdout)                      # only master runs the suites
        self.assertEqual(self.ours_file("release/feature-x", "feature-x.txt"), "part one\n")
        self.assertIsNone(self.ours_file("master", "feature-x.txt"))
        self.assertIn(self.received, git(self.ours, "rev-list", "release/feature-x"))   # built on what the client received
        first = git(self.ours, "rev-parse", "release/feature-x")
        self.client_commit("Client: feature x, second part", {"feature-x.txt": "part one\npart two\n"})
        done = self.import_()
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        self.assertEqual(self.ours_file("release/feature-x", "feature-x.txt"), "part one\npart two\n")
        self.assertIn(first, git(self.ours, "rev-list", "release/feature-x"))
        self.assertNotIn("version won", done.stdout)          # only what changed since the first import came in
        self.assertIn("Changed (1):\n  feature-x.txt", done.stdout)
        message = git(self.ours, "log", "-1", "--format=%B", "release/feature-x")
        self.assertEqual(message.splitlines()[0], "Client: feature x, second part")
        self.assertNotIn("first part", message)                              # since the previous import only

    # ---- the scan

    def refuse_setup(self):
        self.ours_master = git(self.ours, "rev-parse", "master")

    def test_a_deny_listed_term_in_code_is_refused_with_file_and_line(self):
        self.refuse_setup()
        self.client_commit("Client: endpoint", {"app.txt": "one\ntwo\nthree\nendpoint for ZebraCorp\n"})
        self.assert_refused(self.import_(), "app.txt:4: deny-listed term 'zebracorp'")

    def test_a_deny_listed_term_in_a_commit_message_is_refused(self):
        self.refuse_setup()
        self.client_commit(f"Client: fix for the {TERM} team", {"app.txt": "one\ntwo!\nthree\n"})
        self.assert_refused(self.import_(), "message, line 1: deny-listed term 'zebracorp'")

    def test_a_deny_listed_term_in_a_file_name_is_refused(self):
        self.refuse_setup()
        self.client_commit("Client: a runbook", {f"docs/{TERM}-runbook.md": "steps\n"})
        self.assert_refused(self.import_(), f"docs/{TERM}-runbook.md: deny-listed term 'zebracorp' in the file name")

    def test_a_deny_listed_term_in_the_branch_name_is_refused(self):
        self.refuse_setup()
        git(self.client, "switch", "-q", "-c", f"release/{TERM}-portal")
        self.client_commit("Client: portal", {"portal.txt": "portal\n"})
        self.assert_refused(self.import_(), f"branch name 'release/{TERM}-portal': deny-listed term 'zebracorp'")
        self.assertNotIn(TERM, git(self.ours, "branch", "--list"))

    def test_a_secret_is_refused_with_file_and_line(self):
        self.refuse_setup()
        self.client_commit("Client: settings", {
            "appsettings.json": '{\n  "Logging": "Information",\n  "Password": "Hunter2-Secret"\n}\n',
            "db.config": 'ConnectionString = "Server=db01;Database=shop;User Id=app;Password=pa55w0rd!"\n',
        })
        done = self.import_()
        self.assert_refused(done, "appsettings.json:3: a value for Password (Hu...)",
                            "db.config:1: a connection string with a password (pa...)")
        self.assertNotIn("Hunter2-Secret", done.stdout)                      # findings never repeat the secret

    def test_what_is_never_a_secret_comes_in_unrefused(self):
        """A credential scanner's own code and tests: paths, vault references, constants naming themselves, another
        sensitive word, a URL on an example host and a stand-in private key are not secrets."""
        self.client_commit("Client: credential scanner", {"Scanner.cs": "\n".join([
            'private string password = "C:\\\\secret.txt";',
            'var cs = "Server=x;Password=C:\\\\y";',
            '<add key="ApiPassword" value="\\\\\\\\fs01\\\\share" />',
            'public const string HardcodedSecret = "HARDCODED_SECRET";',
            'Add(kind, basic ? "password" : "token");',
            'private const string ClientSecret = "vault:orders-client-secret";',
            'var url = "ftp://user:pa55@host.example/in/a.csv";',
            'repo.Write("k.pem", "-----BEGIN PRIVATE KEY-----\\nMIIE\\n-----END PRIVATE KEY-----\\n");',
        ]) + "\n"})
        done = self.import_()
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        self.assertIn("nothing refused", done.stdout)
        self.assertIn("HARDCODED_SECRET", self.ours_file("master", "Scanner.cs"))

    def test_a_test_s_secret_is_accepted_only_by_its_line_and_mark_and_the_message_records_who(self):
        self.refuse_setup()
        line = 'private const string SecretPassword = "Sup3r-S3cret-Pa55";'
        self.client_commit("Client: scanner tests", {"ScannerTests.cs": f"// the scanner must find it\n{line}\n"})
        mark = f"ScannerTests.cs:2#{hashlib.sha256(line.encode('utf-8')).hexdigest()[:8]}"
        done = self.import_()
        self.assert_refused(done, "ScannerTests.cs:2: a value for SecretPassword (Su...)", f"-Accept '{mark}'")
        self.assertNotIn("Sup3r-S3cret-Pa55", done.stdout)
        # A mark for another line's text, or a line the scan did not refuse, accepts nothing and stops the import.
        self.assert_refused(self.import_("-Accept", "ScannerTests.cs:2#00000000"),
                            "-Accept 'ScannerTests.cs:2#00000000': names no secret the scan found")
        self.assert_refused(self.import_("-Accept", f"{mark},ScannerTests.cs:1#00000000"),
                            "-Accept 'ScannerTests.cs:1#00000000': names no secret the scan found")
        # Exactly what the refusal listed: imported, and both commits say what was accepted and by whom.
        done = self.import_("-Accept", mark)
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        self.assertIn("1 accepted (-Accept)", done.stdout)
        self.assertEqual(self.ours_file("master", "ScannerTests.cs"), f"// the scanner must find it\n{line}\n")
        message = git(self.ours, "log", "-1", "--format=%B", "master")
        self.assertIn("Accepted after review as a test's values, not secrets (-Accept), by t <t@t>", message)
        self.assertIn("- ScannerTests.cs:2: a value for SecretPassword (Su...)", message)
        self.assertNotIn("Sup3r-S3cret-Pa55", message)
        self.assertIn("Client-Commit: ", message.splitlines()[-1])

    def test_a_deny_listed_term_is_never_accepted(self):
        self.refuse_setup()
        self.client_commit("Client: endpoint", {"app.txt": "one\ntwo\nthree\nendpoint for ZebraCorp\n"})
        done = self.import_("-Accept", "app.txt:4#00000000")
        self.assert_refused(done, "app.txt:4: deny-listed term 'zebracorp'", "names no secret the scan found")
        self.assertNotIn("can be accepted", done.stdout)                    # only secrets are offered for -Accept

    def test_a_committed_env_file_is_refused_and_never_imported(self):
        self.refuse_setup()
        git(self.client, "add", "-f", "--", f"{FOLDER}/backend/.env")
        git(self.client, "commit", "-q", "-m", "Client: settings file", "--", FOLDER)
        git(self.client, "push", "-q", "origin", "HEAD")
        self.assert_refused(self.import_(), "backend/.env: a .env file, committed in the platform folder: never imported")

    # ---- master stays deployable

    def test_master_is_pushed_only_when_the_suites_pass(self):
        self.ours_master = git(self.ours, "rev-parse", "master")
        self.client_commit("Client: a change", {"app.txt": "one\ntwo\nthree\nfour\n"})
        done = self.import_(suites="fail")
        self.assertEqual(done.returncode, 1, done.stdout)
        self.assertIn("stand-in suites: FAILED", done.stdout)
        self.assertIn("Not pushed: master stays deployable", done.stdout)
        self.assertEqual(git(self.ours, "rev-parse", "master"), self.ours_master)          # not pushed
        self.assertIn("four", (self.work / "app.txt").read_text())                         # merged locally only

    def test_step_programs_the_merge_left_out_of_date_are_built_before_the_suites(self):
        """A client's change to a C# step program leaves it stale, and run-suites.ps1 runs nothing on stale programs:
        the import builds them first (bootstrap stage 6). Stand-ins: step-programs.ps1 reports one stale until stage 6
        has run, and bootstrap.ps1 says what it was asked."""
        (self.work / "scripts" / "step-programs.ps1").write_text(
            "function Get-StepProgramsWantHere([string]$Root) { return 'want' }\n"
            "function Get-StaleStepPrograms([string]$Root, [string]$Want) {\n"
            "    if (-not (Test-Path (Join-Path $Root 'built.txt'))) { [pscustomobject]@{ Program = 'Fingerprinting.Cli'; Why = 'out of date' } }\n"
            "}\n")
        (self.work / "scripts" / "bootstrap.ps1").write_text(
            "param([int]$Stage = 0)\n"
            "Set-Content -Path (Join-Path (Split-Path $PSScriptRoot) 'built.txt') -Value 'x'\n"
            "Write-Host \"stand-in bootstrap: stage $Stage\"\n")
        (self.work / ".gitignore").write_text("backend/.env\nbuilt.txt\n")
        git(self.work, "add", "-A"); git(self.work, "commit", "-q", "-m", "ours: the step program helpers")
        git(self.work, "push", "-q", "origin", "master")
        self.client_commit("Client: a change", {"app.txt": "one\ntwo\nthree\nfour\n"})
        done = self.import_()
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        self.assertIn("Building the C# step programs the merge left out of date (1: Fingerprinting.Cli)", done.stdout)
        self.assertLess(done.stdout.index("stand-in bootstrap: stage 6"), done.stdout.index("stand-in suites: passed"))

    def test_a_merge_bringing_a_migration_brings_the_database_to_it_before_the_suites(self):
        """A client's migration (or seed data, registration, job or catalog item) leaves this machine's database behind,
        and tests that write to it fail on the older schema: the import runs bootstrap stages 7 and 8 first. A merge
        that changes none of those leaves the database alone. Stand-in: bootstrap.ps1 says what it was asked."""
        (self.work / "scripts" / "bootstrap.ps1").write_text(
            "param([int]$Stage = 0)\nWrite-Host \"stand-in bootstrap: stage $Stage\"\n")
        git(self.work, "add", "-A"); git(self.work, "commit", "-q", "-m", "ours: the bootstrap")
        git(self.work, "push", "-q", "origin", "master")
        self.client_commit("Client: a change", {"app.txt": "one\ntwo\nthree\nfour\n"})
        done = self.import_()
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        self.assertNotIn("stand-in bootstrap", done.stdout)

        self.client_commit("Client: a migration", {"backend/alembic/versions/a1_add_a_column.py": "revision = 'a1'\n"})
        done = self.import_()
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        self.assertIn("Bringing this machine's database to the merge (1 migration", done.stdout)
        out = done.stdout
        self.assertLess(out.index("stand-in bootstrap: stage 7"), out.index("stand-in bootstrap: stage 8"))
        self.assertLess(out.index("stand-in bootstrap: stage 8"), out.index("stand-in suites: passed"))

    def test_all_suites_runs_every_suite(self):
        self.client_commit("Client: a change", {"app.txt": "one\ntwo\nthree\nfour\n"})
        done = self.import_("-AllSuites")
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        self.assertIn("stand-in suites: passed (asked: every suite)", done.stdout)

    def test_skipped_suites_keep_the_merge_local_unless_pushed_with_a_reason_which_the_message_records(self):
        self.ours_master = git(self.ours, "rev-parse", "master")
        self.client_commit("Client: a change", {"app.txt": "one\ntwo\nthree\nfour\n"})
        # -Push with -SkipSuites but no reason: refused before anything happens.
        self.assert_refused(self.import_("-SkipSuites"), "-Push with -SkipSuites needs -Reason")
        # Without -Push: merged locally, no suite run, not pushed; the message says the suites were not run.
        done = ps(self.work / "scripts" / "import-client-changes.ps1", "-Platform", str(self.platform), "-Repository",
                  str(self.work), "-DenyList", str(self.deny), "-SkipSuites", env={"MP_TEST_SUITES": "fail"})
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        self.assertNotIn("stand-in suites", done.stdout)
        self.assertIn("No suite run (-SkipSuites)", done.stdout)
        self.assertIn("Not pushed (no -Push)", done.stdout)
        self.assertEqual(git(self.ours, "rev-parse", "master"), self.ours_master)
        local = git(self.work, "log", "-1", "--format=%B", "master")
        self.assertIn("The suites were not run on this merge (-SkipSuites), by t <t@t>", local)
        self.assertIn("Reason: none given (not pushed by the import)", local)

    def test_a_push_without_suites_records_who_skipped_them_and_why(self):
        self.client_commit("Client: a change", {"app.txt": "one\ntwo\nthree\nfour\n"})
        done = self.import_("-SkipSuites", "-Reason", "The client needs the fix today; the suites run tonight", suites="fail")
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        self.assertIn("Pushed our master", done.stdout)
        message = git(self.ours, "log", "-1", "--format=%B", "master")
        self.assertIn("The suites were not run on this merge (-SkipSuites), by t <t@t>, as ", message)
        self.assertIn("Reason: The client needs the fix today; the suites run tonight", message)
        self.assertIn("Client-Commit: ", message.splitlines()[-1])                # the trailer stays last

    # ---- our delivery tooling: ours alone

    def test_a_client_copy_of_our_scripts_left_by_an_older_delivery_is_never_taken(self):
        """An older delivery put our scripts in the client's folder, and the client edited one there. Ours stay as
        they are; the client's other change comes in."""
        self.client_commit("Client: older delivery's scripts", {f"scripts/{name}": (SCRIPTS / name).read_text(encoding="utf-8")
                                                                for name in OURS_ALONE})
        self.client_commit("Client: tweak the update script, and the app",
                           {"scripts/update-platform.ps1": "Write-Host 'the client version'\n", "app.txt": "one\ntwo, tuned\nthree\n"})
        done = self.import_()
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        self.assertIn("Not taken, ours alone (an older delivery left them in the client's folder) (4):", done.stdout)
        self.assertEqual(self.ours_file("master", "app.txt"), "one\ntwo, tuned\nthree\n")
        for name in OURS_ALONE:
            self.assertEqual(self.ours_file("master", f"scripts/{name}"), (SCRIPTS / name).read_text(encoding="utf-8"), name)

    def test_a_client_commit_only_removing_our_scripts_brings_nothing_in(self):
        self.ours_master = git(self.ours, "rev-parse", "master")
        self.client_commit("Client: older delivery's scripts", {f"scripts/{name}": (SCRIPTS / name).read_text(encoding="utf-8")
                                                                for name in OURS_ALONE})
        self.client_commit("Client: remove the delivery scripts", {f"scripts/{name}": None for name in OURS_ALONE})
        done = self.import_()
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        self.assertIn("Nothing new to import", done.stdout)
        self.assertEqual(git(self.ours, "rev-parse", "master"), self.ours_master)

    def test_an_extension_the_client_was_never_delivered_is_never_taken_for_a_deletion(self):
        """An installation-specific extension (backend/app/extensions/<package>/) the delivery left out: the client's
        folder lacks it, the import says so and leaves ours as it is; the client's change comes in. One the client was
        delivered (-IncludeExtension) is imported like any other folder."""
        package = self.work / "backend" / "app" / "extensions" / "sample_ext"
        package.mkdir(parents=True)
        (package / "__init__.py").write_text("EXTENSION = None\n")
        (package / "extension.json").write_text('{"id": "sample-ext", "inputPaths": []}\n')
        git(self.work, "add", "-A"); git(self.work, "commit", "-q", "-m", "ours: an extension")
        git(self.work, "push", "-q", "origin", "master")
        self.deliver_and_check()
        self.assertFalse((self.platform / "backend" / "app" / "extensions" / "sample_ext").exists())
        self.client_commit("Client: tune the app", {"app.txt": "one\ntwo, tuned\nthree\n"})
        done = self.import_()
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        self.assertIn("Not touched, extensions the client's folder does not have (never delivered there): sample_ext",
                      done.stdout)
        self.assertEqual(self.ours_file("master", "app.txt"), "one\ntwo, tuned\nthree\n")
        self.assertEqual(self.ours_file("master", "backend/app/extensions/sample_ext/__init__.py"), "EXTENSION = None\n")
        # Delivered with it, then changed by the client: imported.
        git(self.work, "pull", "-q", "origin", "master")
        done = self.deliver("-IncludeExtension", "sample-ext")
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        self.client_commit("Client: the extension's tweak", {"backend/app/extensions/sample_ext/__init__.py": "EXTENSION = 1\n"})
        done = self.import_()
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        self.assertNotIn("Not touched, extensions", done.stdout)
        self.assertEqual(self.ours_file("master", "backend/app/extensions/sample_ext/__init__.py"), "EXTENSION = 1\n")

    def test_files_the_clients_ignore_rules_hid_are_never_taken_for_deletions(self):
        """An older delivery into a shared repository whose root .gitignore ignores artifacts/ never committed our file
        under an artifacts folder, so the client's branch lacks it. The import keeps it, says why, and takes the
        client's own change."""
        (self.work / "web" / "artifacts").mkdir(parents=True)
        (self.work / "web" / "artifacts" / "renderers.tsx").write_text("export const renderers = {};\n")
        git(self.work, "add", "-A"); git(self.work, "commit", "-q", "-m", "ours: artifact views")
        git(self.work, "push", "-q", "origin", "master")
        self.deliver_and_check()
        # As an older delivery left it: the client's rule, and our file never committed on the client's branch.
        (self.client / ".gitignore").write_text("artifacts/\nbin/\n")
        git(self.client, "add", ".gitignore")
        git(self.client, "rm", "-q", "--cached", "--", f"{FOLDER}/web/artifacts/renderers.tsx")
        git(self.client, "commit", "-q", "-m", "Client: the shared repository's ignore rules")
        git(self.client, "push", "-q")
        self.client_commit("Client: a change", {"app.txt": "one\ntwo, the client's\nthree\n"})
        done = self.import_()
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        self.assertIn("Kept, not deleted: missing from the client's folder because the client's ignore rules hide them "
                      "(1):\n  web/artifacts/renderers.tsx (.gitignore:1:artifacts/)", done.stdout)
        self.assertEqual(self.ours_file("master", "web/artifacts/renderers.tsx"), "export const renderers = {};\n")
        self.assertEqual(self.ours_file("master", "app.txt"), "one\ntwo, the client's\nthree\n")
        self.assertNotIn("web/artifacts", done.stdout.split("Deleted", 1)[1] if "Deleted" in done.stdout else "")

    def test_the_script_runs_only_from_our_working_repository(self):
        self.ours_master = git(self.ours, "rev-parse", "master")
        self.client_commit("Client: a change", {"app.txt": "x\n"})
        copy = Path(self.tmp.name) / "elsewhere" / "scripts"
        copy.mkdir(parents=True)
        shutil.copy2(self.work / "scripts" / "import-client-changes.ps1", copy / "import-client-changes.ps1")
        done = ps(copy / "import-client-changes.ps1", "-Platform", str(self.platform), "-Repository", str(self.work),
                  "-DenyList", str(self.deny), env={"MP_TEST_SUITES": "pass"})
        self.assert_refused(done, "is not our working repository's")

    # ---- a delivery over client commits not yet imported

    def test_a_delivery_over_unimported_client_commits_warns_lists_them_and_carries_on(self):
        self.client_commit("Client: hotfix in the app", {"app.txt": "one\ntwo, hot-fixed\nthree\n"})
        delivered = self.deliver()
        self.assertEqual(delivered.returncode, 0, delivered.stdout + delivered.stderr)
        self.assertIn("Warning: the client's branch has 1 commit(s) in the platform folder that our repository has not imported", delivered.stdout)
        self.assertIn("This delivery overwrites their changes to our files", delivered.stdout)
        self.assertIn("Client: hotfix in the app", delivered.stdout)
        # Delivered: our files, the client's fix overwritten, as the warning said.
        self.assertEqual((self.platform / "app.txt").read_text(), "one\ntwo\nthree\n")
        self.assertEqual((self.platform / "feature.txt").read_text(), "built for another installation\n")
        self.assertEqual(self.record()["commit"], git(self.ours, "rev-parse", "master"))
        # -Force, which earlier copies needed here, is still accepted, and changes nothing.
        self.assertEqual(self.deliver("-Force").returncode, 0)

    def test_after_an_import_the_delivery_brings_the_client_change_back_without_a_warning(self):
        self.client_commit("Client: hotfix in the app", {"app.txt": "one\ntwo, hot-fixed\nthree\n"})
        done = self.import_()
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        delivered = self.deliver()
        self.assertEqual(delivered.returncode, 0, delivered.stdout + delivered.stderr)
        self.assertNotIn("Warning: the client's branch", delivered.stdout)
        # The delivery brings back the client's fix and our feature together.
        self.assertEqual((self.platform / "app.txt").read_text(), "one\ntwo, hot-fixed\nthree\n")
        self.assertEqual((self.platform / "feature.txt").read_text(), "built for another installation\n")
        self.assertEqual(self.record()["commit"], git(self.ours, "rev-parse", "master"))

    # ---- the platform at the root of a client's repository

    def test_an_import_from_a_root_layout(self):
        """A second client keeps the platform at the root of a repository dedicated to it, created by its git host
        with a README.md and .gitignore of its own. Its changes come into our master like a folder's do; the host's
        files were replaced by ours at the first delivery, and its own history from before is not a client change."""
        root = Path(self.tmp.name)
        seed = root / "root-seed"
        seed.mkdir()
        (seed / "README.md").write_text("# platform-repository\n")
        (seed / ".gitignore").write_text("*.log\n")
        git(seed, "init", "-q", "-b", "main"); git(seed, "add", "-A"); git(seed, "commit", "-q", "-m", "Initial commit")
        remote = root / "root-client.git"
        subprocess.run(["git", "init", "-q", "--bare", str(remote)], check=True)
        git(seed, "push", "-q", str(remote), "main")
        git(remote, "symbolic-ref", "HEAD", "refs/heads/main")
        client = root / "root-client"
        subprocess.run(["git", "clone", "-q", str(remote), str(client)], check=True)
        git(client, "config", "user.name", "client"); git(client, "config", "user.email", "client@client-b.example")
        delivered = ps(self.source / "scripts" / "update-platform.ps1", "-Source", str(self.source), "-Platform",
                       str(client), "-Branch", "main", "-Push")
        self.assertEqual(delivered.returncode, 0, delivered.stdout + delivered.stderr)
        self.assertIn("Replaced with ours, the client's own file of the same name (1):\n  .gitignore", delivered.stdout)
        self.assertFalse((client / "scripts" / "update-platform.ps1").exists())          # ours alone: never delivered
        # The client changes the platform at the root, and adds a file of its own.
        (client / "app.txt").write_text("one\ntwo, at the root\nthree\n")
        (client / "OPERATIONS.md").write_text("how we run it\n")
        git(client, "add", "-A"); git(client, "commit", "-q", "-m", "Client B: root changes"); git(client, "push", "-q")
        done = ps(self.work / "scripts" / "import-client-changes.ps1", "-Platform", str(client), "-Repository",
                  str(self.work), "-DenyList", str(self.deny), "-Push", env={"MP_TEST_SUITES": "pass"})
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        self.assertIn("platform at the repository root", done.stdout)
        self.assertIn("Client commits since the platform arrived: 1", done.stdout)       # not the host's Initial commit
        self.assertEqual(self.ours_file("master", "app.txt"), "one\ntwo, at the root\nthree\n")
        self.assertEqual(self.ours_file("master", "OPERATIONS.md"), "how we run it\n")
        self.assertEqual(self.ours_file("master", "feature.txt"), "built for another installation\n")
        self.assertEqual(self.ours_file("master", ".gitignore"), "backend/.env\n")      # ours, never the host's
        self.assertIsNone(self.ours_file("master", "PLATFORM_SOURCE.json"))
        for name in OURS_ALONE:                       # missing from the client's root: expected, never a deletion
            self.assertEqual(self.ours_file("master", f"scripts/{name}"), (SCRIPTS / name).read_text(encoding="utf-8"), name)
        message = git(self.ours, "log", "-1", "--format=%B", "master")
        self.assertEqual(message.splitlines()[0], "Client B: root changes")
        # And the next delivery to that root waits for nothing: the import recorded the client's commit.
        again = ps(self.source / "scripts" / "update-platform.ps1", "-Source", str(self.source), "-Platform",
                   str(client), "-Branch", "main")
        self.assertEqual(again.returncode, 0, again.stdout + again.stderr)
        self.assertEqual((client / "feature.txt").read_text(), "built for another installation\n")

    # ---- refusals before anything happens

    def test_uncommitted_changes_in_our_repository_are_refused(self):
        self.ours_master = git(self.ours, "rev-parse", "master")
        self.client_commit("Client: a change", {"app.txt": "x\n"})
        (self.work / "kept.txt").write_text("edited in our working repository\n")
        done = self.import_()
        self.assertEqual(done.returncode, 1, done.stdout)
        self.assertIn("our working repository has uncommitted changes", done.stdout)

    def test_a_client_branch_behind_its_remote_is_refused(self):
        self.ours_master = git(self.ours, "rev-parse", "master")
        self.client_commit("Client: a change", {"app.txt": "x\n"})
        git(self.client, "reset", "-q", "--hard", "HEAD~1")
        done = self.import_()
        self.assertEqual(done.returncode, 1, done.stdout)
        self.assertIn("does not match origin/main", done.stdout)

    def test_a_received_commit_our_repository_lacks_is_refused(self):
        self.ours_master = git(self.ours, "rev-parse", "master")
        record = self.record()
        record["commit"] = "0123456789abcdef0123456789abcdef01234567"
        (self.platform / "PLATFORM_SOURCE.json").write_text(json.dumps(record, indent=2) + "\n", encoding="utf-8")
        self.client_commit("Client: a change", {"app.txt": "x\n"})
        self.assert_refused(self.import_(), "which our repository does not have")


if __name__ == "__main__":
    unittest.main()
