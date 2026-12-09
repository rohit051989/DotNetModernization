"""Hardcoded path analysis (app.paths, 38-PATH-CLASSIFICATION.md): path types by Regex rules for every example in the
meeting's path catalogue and the negative cases; category, actual usage and PASS / FAIL / REVIEW for every scenario
the requirement lists (certificate, logging, static content, user location, data storage, temporary, library,
network, relative and run-time, .NET, multiple usages, unknown); the LLM categorisation's export and answer check; the existing scanner's
paths reused; and the repository's rows.

Uses stdlib unittest, same rationale as test_repository_ingest.py.
"""
import json
import tempfile
import types as pytypes
import unittest
from unittest import mock
import uuid
from pathlib import Path

from app import models
from app.paths import detect, llm, rules, types, validate
from app.paths.detect import path_type_of
from app.paths.usage import SourceIndex, find_usage

# The meeting's catalogue (Appendix A), with the valid form of its malformed FTP, SFTP, Azure and WebDAV examples.
CATALOGUE = {
    r"C:\inetpub\wwwroot\MyApp\appsettings.json": "WINDOWS_ABSOLUTE",
    r"..\Logs\error.log": "RELATIVE",
    r"Data\users.db": "RELATIVE",
    r"C:Projects\config.xml": "DRIVE_RELATIVE",
    r"\\?\C:\VeryLongFolderPath\file.txt": "EXTENDED_LENGTH",
    r"\\?\Volume{26a21bda-a627-11d7-9931-806e6f6e6963}\Logs\app.log": "VOLUME_GUID",
    r"\\FileServer01\AppData\Exports\report.csv": "UNC",
    r"\\192.168.1.50\C$\ProgramData\MyApp\settings.ini": "ADMIN_SHARE",
    r"\\localhost\SharedDocs\template.docx": "UNC",
    r"Z:\Backups\database_2026.bak": "WINDOWS_ABSOLUTE",              # mapped or local: a scan cannot tell
    r"\\corp.domain.local\Departments\Finance\invoices.xlsx": "UNC",  # DFS cannot be confirmed from the code
    r"\\sharepoint.example@SSL\DavWWWRoot\sites\Docs\file.pdf": "WEBDAV",
    "~/App_Data/local.mdf": "APP_RELATIVE",
    "file:///C:/MyApp/Docs/manual.pdf": "FILE_URI",
    "file://FileServer01/AppData/Exports/report.csv": "UNC_FILE_URI",
    "ftp://myserver.example/in/file.txt": "FTP_URI",
    "ftps://myserver.example/in/file.txt": "FTP_URI",
    "sftp://myserver.example/in/file.txt": "SFTP_URI",
    "https://myapp.example/docs/manual.pdf": "HTTP_URI",
    "https://account.blob.core.windows.net/container/file.pdf": "CLOUD_STORAGE_URI",
    r"\\.\pipe\MyAppIpcPipe": "NAMED_PIPE",
    r"\\.\PhysicalDrive0": "PHYSICAL_DEVICE",
    r"%TEMP%\MyApp\work.tmp": "ENVIRONMENT_VARIABLE",
}

NOT_PATHS = [
    "ftp://://myserver.com", "sftp://://myserver.com", "https://windows.net",            # as supplied: malformed
    r"\\://sharepoint.com@SSL\DavWWWRoot\sites\Docs\file.pdf",
    "https://myapp.com", "https://api.example/v1/accounts",                               # endpoints, not files
    "http://schemas.microsoft.com/winfx/2006/xaml",
    "C:", "Saved on the C: drive", "see file.pdf for details", "api/v1/content/terms",    # ordinary text and routes
    r"CORP\svc_account", "Logging:File:Path", "a:b", r"^\d+$", "{root}\\logs", "NUL",
    r".\private$\accounts-events", r"\\WcfCatalog\.Host\.exe\.config$",                  # MSMQ queue, a regex
]


class PathTypeTests(unittest.TestCase):
    def test_every_catalogue_example_has_its_path_type(self):
        for value, expected in CATALOGUE.items():
            with self.subTest(value=value):
                self.assertEqual(path_type_of(value), expected)

    def test_ordinary_text_urls_and_malformed_examples_are_not_paths(self):
        for value in NOT_PATHS:
            with self.subTest(value=value):
                self.assertIsNone(path_type_of(value))

    def test_every_path_type_is_in_the_categories_json(self):
        known = set(types.path_type_ids())
        self.assertTrue(set(CATALOGUE.values()) <= known)
        for kind in ("RESERVED_DEVICE", "CONTENT_ROOT", "WEB_ROOT", "BASE_DIRECTORY", "SPECIAL_FOLDER", "MAP_PATH",
                     "TEMP_DIRECTORY", "ENVIRONMENT_VARIABLE"):
            self.assertIn(kind, known)

    def test_credentials_and_query_strings_are_never_shown(self):
        self.assertEqual(detect.display_value("ftp://user:pa55@host.example/in/a.csv"), "ftp://***@host.example/in/a.csv")
        self.assertEqual(detect.display_value("https://acct.blob.core.windows.net/c/f.pdf?sv=1&sig=abc"),
                         "https://acct.blob.core.windows.net/c/f.pdf?…")


class SourceTests(unittest.TestCase):
    def test_csharp_literals_runtime_apis_and_device_names(self):
        code = r'''
namespace A;
// "C:\in\a\comment.txt" is never a finding
public class Svc {
    public const string Share = @"\\fileserver01\app\archive";
    private string password = "C:\\secret.txt";
    void M(IWebHostEnvironment env) {
        var assets = System.IO.Path.Combine(env.WebRootPath, "img");
        File.WriteAllText("NUL", "x");
        Console.WriteLine("CON");
        var root = AppContext.BaseDirectory;
        var data = Environment.GetFolderPath(Environment.SpecialFolder.CommonApplicationData);
        var db = Server.MapPath("~/App_Data/local.mdf");
    }
}'''
        found = {(f.line, f.path_type, f.resolution) for f in detect.from_csharp(code, "A/Svc.cs")}
        self.assertEqual(found, {
            (5, "UNC", "literal"), (9, "RESERVED_DEVICE", "literal"), (8, "WEB_ROOT", "WEB_ROOT"),
            (11, "BASE_DIRECTORY", "BASE_DIRECTORY"), (12, "SPECIAL_FOLDER", "SPECIAL_FOLDER"),
            (13, "APP_RELATIVE", "MAP_PATH")})

    def test_json_keys_and_secrets(self):
        text = json.dumps({"Archive": {"SharePath": r"\\fs01\arch"}, "Db": {"ConnectionString": r"Server=x;Password=C:\y"},
                           "Api": {"ClientSecret": r"C:\z"}, "Vault": {"SecretsDir": r"C:\Vault\secrets"}}, indent=1)
        found = {(f.key, f.value) for f in detect.from_json(text, "appsettings.json")}
        self.assertEqual(found, {("Archive:SharePath", r"\\fs01\arch"), ("Vault:SecretsDir", r"C:\Vault\secrets")})

    def test_xml_elements_over_several_lines_each_with_its_own_key(self):
        text = '\n'.join([
            '<configuration><appSettings><add key="ExportDir" value="D:\\Exports" /><add key="ApiPassword" value="C:\\x" /></appSettings>',
            '<aspNetCore processPath=".\\App.exe"',
            '   stdoutLogFile="C:\\logs\\stdout" >',
            '  <environmentVariable name="VAULT_SECRETS_DIR" value="C:\\Vault\\secrets" />',
            '</aspNetCore>',
            '<file value="C:\\logs\\audit.log" /></configuration>'])
        found = {(f.line, f.key, f.value) for f in detect.from_xml(text, "web.config")}
        self.assertEqual(found, {
            (1, "ExportDir", "D:\\Exports"), (2, "aspNetCore@processPath", ".\\App.exe"),
            (3, "aspNetCore@stdoutLogFile", "C:\\logs\\stdout"), (4, "VAULT_SECRETS_DIR", "C:\\Vault\\secrets"),
            (6, "file", "C:\\logs\\audit.log")})

    def test_build_tooling_is_not_scanned(self):
        with tempfile.TemporaryDirectory() as folder:
            Path(folder, "nuget.config").write_text('<add key="feed" value="..\\Packages\\a.nupkg" />', encoding="utf-8")
            Path(folder, "app.config").write_text('<add key="Out" value="D:\\Out\\a.csv" />', encoding="utf-8")
            self.assertEqual([f.file for f in detect.detect(Path(folder))], ["app.config"])


def decide(value, path_type=None, key=None, code_name=None, calls=(), in_class=None):
    """Category, actual usage and status of one path, as the service decides them."""
    kind = path_type or detect.path_type_of(value)
    uses = [rules.Use(tuple(calls), in_class)] if calls else []
    c = rules.classify(path_type=kind, value=value, key=key, code_name=code_name, uses=uses)
    return c.category, validate.validate(category=c.category, path_type=kind).status, c.actual_usage


class ScenarioTests(unittest.TestCase):
    """The requirement's testing list (section 6): each scenario's category and status."""

    def check(self, expected_category, expected_status, *args, **kwargs):
        category, status, usage = decide(*args, **kwargs)
        self.assertEqual((category, status), (expected_category, expected_status), usage)
        return usage

    def test_certificate_paths_fail(self):
        usage = self.check("CERTIFICATE", "FAIL", r"C:\Accounts\Certificates\server.pfx", calls=["X509 load"],
                           in_class="CertificateLoader")
        self.assertIn("X509 certificate loading", usage)
        self.check("SECRET_LOCATION", "FAIL", r"C:\EnterpriseVault\secrets\App", key="ENTERPRISE_VAULT_SECRETS_DIR")
        self.check("CERTIFICATE", "FAIL", r"C:\Certs\App", key="Certificates:Folder")     # a certificate folder

    def test_logging_directories_fail(self):
        self.check("LOGGING", "FAIL", "C:\\logs\\App\\", key="Logging:File:Path")
        self.check("LOGGING", "FAIL", "C:\\data\\out\\", calls=["File.Write"], in_class="FileLoggerProvider")
        self.check("LOGGING", "FAIL", r"C:\logs\App\stdout", key="aspNetCore@stdoutLogFile")

    def test_static_content_fails_with_its_recommendation(self):
        usage = self.check("FILE_READ", "FAIL", r"C:\Accounts\Content\terms.pdf", key="Content:FilePath",
                           calls=["File.Read"], in_class="ContentMiddleware")
        self.assertTrue(usage.startswith("PDF content loading"))
        self.assertIn("mounted network volume", types.recommendation_of("FILE_READ"))

    def test_user_folders_are_left_to_the_llm(self):                      # no User category (25 Nov meeting)
        self.check("REVIEW", "REVIEW", r"C:\Users\svc_app\Documents\exports", key="Export:Folder")
        self.check("REVIEW", "REVIEW", r"%USERPROFILE%\AppData\cache.dat")
        self.check("REVIEW", "REVIEW", "Environment.GetFolderPath(Environment.SpecialFolder.UserProfile)",
                   path_type="SPECIAL_FOLDER")

    def test_data_storage_needs_the_code_to_write_there(self):
        self.check("FILE_WRITE", "FAIL", r"D:\Data\Statements", calls=["File.Copy"], in_class="StatementArchiver")
        self.check("FILE_WRITE", "PASS", "Environment.GetFolderPath(Environment.SpecialFolder.CommonApplicationData)",
                   path_type="SPECIAL_FOLDER")

    def test_temporary_paths(self):
        self.check("TEMPORARY", "PASS", "Path.Combine(Path.GetTempPath(), \"x.tmp\")", path_type="TEMP_DIRECTORY")
        self.check("TEMPORARY", "PASS", r"%TEMP%\MyApp\work.tmp")
        self.check("TEMPORARY", "FAIL", r"D:\Work\scratch", key="Processing:TempFolder")

    def test_algorithm_and_library_paths(self):
        self.check("LIBRARY", "FAIL", r"C:\Algorithms\Pricing.dll", calls=["Assembly.Load"], in_class="PluginLoader")
        self.check("LIBRARY", "FAIL", r"C:\Native\crypto.dll")

    def test_network_and_shared_paths(self):
        for value in (r"\\fileserver01\accounts\archive", r"\\192.168.1.50\C$\ProgramData\a.ini",
                      "sftp://partner.example/in/a.csv"):
            with self.subTest(value=value):
                self.check("FILE_EXCHANGE", "FAIL", value)

    def test_relative_and_run_time_paths_pass(self):
        self.check("EXECUTABLE", "PASS", r".\Accounts.CoreApi.exe", key="aspNetCore@processPath")
        self.check("APP_RUNTIME", "PASS", "Path.Combine(AppContext.BaseDirectory, \"a.xml\")",
                   path_type="BASE_DIRECTORY")
        self.check("APP_RUNTIME", "PASS", "env.ContentRootPath", path_type="CONTENT_ROOT")
        self.check("CONFIGURATION", "PASS", r"..\Config\settings.json", calls=["File.Read"], in_class="Loader")

    def test_dotnet_specific_paths(self):
        self.check("APP_RUNTIME", "PASS", "env.WebRootPath", path_type="WEB_ROOT")
        self.check("EXECUTABLE", "FAIL", r"C:\Tools\convert.exe", calls=["Process.Start"], in_class="Converter")

    def test_several_usages_are_all_listed_and_reviewed(self):
        category, status, usage = decide(r"C:\Shared\bundle.pfx", calls=["X509 load", "Process.Start"], in_class="Setup")
        self.assertEqual((category, status), ("REVIEW", "REVIEW"))
        self.assertIn("X509 certificate loading", usage)
        self.assertIn("Process execution", usage)

    def test_unknown_and_ambiguous_paths_are_reviewed_never_guessed(self):
        for value, key in ((r"D:\Data\X1", None), (r"C:\App\Archive", "Archive:Folder"), (r"C:\App\Login", "Login:Dir")):
            with self.subTest(value=value):
                self.check("REVIEW", "REVIEW", value, key=key)
        self.check("REVIEW", "REVIEW", r"\\.\pipe\MyAppIpcPipe")
        self.check("REVIEW", "REVIEW", r"\\.\PhysicalDrive0")


FILES = {
    "src/Api/Settings.cs": 'public sealed class ContentSettings { public const string SectionName = "Content"; '
                           'public string FilePath { get; set; } }\n'
                           'public sealed class FileLoggerSettings { public const string SectionName = "Logging:File"; '
                           'public string Path { get; set; } }\n',
    "src/Api/ContentMiddleware.cs": "public sealed class ContentMiddleware {\n  private readonly ContentSettings _settings;\n"
                                    "  void Invoke() {\n    var bytes = File.ReadAllBytes(_settings.FilePath);\n  }\n}\n",
    "src/Api/FileLoggerProvider.cs": "public sealed class FileLoggerProvider {\n  private readonly FileLoggerSettings _settings;\n"
                                     "  void Write(string l) {\n    File.AppendAllText(_settings.Path, l);\n  }\n}\n",
    "src/Infra/Platform.cs": 'public static class Platform {\n  public const string Certificate = @"C:\\Certs\\server.pfx";\n'
                             '  public static object Load() => new X509Certificate2(Certificate);\n'
                             '  public const string Pipe = @"\\\\.\\pipe\\AppIpc";\n'
                             '  public static void Drop(string src, string n) {\n'
                             '    var target = System.IO.Path.Combine(@"D:\\Exchange\\out", n);\n'
                             '    File.Copy(src, target);\n  }\n}\n',
    "src/Api/appsettings.json": json.dumps({"Content": {"FilePath": r"C:\App\Content\terms.pdf"},
                                            "Logging": {"File": {"Path": "C:\\logs\\App\\"}},
                                            "Storage": {"Root": r"D:\Data\X1"}}, indent=2),
}


def write_repository(root: Path) -> None:
    for relative, text in FILES.items():
        path = root / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")


class RepositoryRuleTests(unittest.TestCase):
    """The whole chain on a small repository: detection, usage, category, status."""

    def test_each_path_follows_its_use_in_the_code(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            write_repository(root)
            index, result = SourceIndex(root), {}
            for f in detect.detect(root):
                usage = find_usage(index, path_file=f.file, line=f.line, key=f.key, declaring_type=f.declaring_type)
                c = rules.classify(path_type=f.path_type, value=f.value, key=f.key, code_name=f.code_name or usage.code_name,
                                   uses=[rules.Use(tuple(u.calls), u.in_class) for u in usage.uses])
                result[f"{f.file}:{f.line}"] = (c.category, validate.validate(category=c.category, path_type=f.path_type).status)
        self.assertEqual(result, {
            "src/Api/appsettings.json:3": ("FILE_READ", "FAIL"),          # a .pdf the code only reads
            "src/Api/appsettings.json:7": ("LOGGING", "FAIL"),            # a logger writes there
            "src/Api/appsettings.json:11": ("REVIEW", "REVIEW"),          # no use found
            "src/Infra/Platform.cs:2": ("CERTIFICATE", "FAIL"),           # loaded with X509Certificate2
            "src/Infra/Platform.cs:4": ("REVIEW", "REVIEW"),              # a named pipe
            "src/Infra/Platform.cs:6": ("FILE_WRITE", "FAIL"),              # files are copied into it
        })

    def test_words_match_whole_never_a_prefix(self):
        self.assertEqual(rules.words("Logging:File:Path"), {"logging", "file", "path"})


class UsageOutsideTheNamedLiteralTests(unittest.TestCase):
    """Paths the code uses without naming them as a literal (reviewer, 27 Nov: a path no code uses is not shown): a path
    built at run time followed through its name; a web.config value IIS uses; an environment variable a library reads."""

    FILES = {
        "src/App/Program.cs": "public static class Program {\n  static void Build() {\n"
                              "    config.AddJsonFile(\"a.json\").AddEnterpriseVaultSecrets();\n  }\n}\n",
        "src/App/Work.cs": "public sealed class Work {\n"
                           "  private readonly string _dir = Path.Combine(Path.GetTempPath(), \"w\");\n"
                           "  public Work() {\n    Directory.CreateDirectory(_dir);\n  }\n"
                           "  void Run() {\n    var path = Path.GetTempFileName();\n    File.WriteAllText(path, \"x\");\n  }\n"
                           "  void Other() {\n    var name = path;\n  }\n}\n",
    }

    def usage(self, **kwargs):
        with tempfile.TemporaryDirectory() as folder:
            for relative, text in self.FILES.items():
                Path(folder, relative).parent.mkdir(parents=True, exist_ok=True)
                Path(folder, relative).write_text(text, encoding="utf-8")
            return find_usage(SourceIndex(Path(folder)), declaring_type=None, **kwargs)

    def test_a_field_built_at_run_time_is_followed_through_its_file(self):
        found = self.usage(path_file="src/App/Work.cs", line=2, key=None)
        self.assertEqual((found.found_by, found.code_name), ("code-name", "_dir"))
        self.assertIn(("src/App/Work.cs", 4, ["Directory.Create"]), [(u.file, u.line, u.calls) for u in found.uses])

    def test_a_local_is_followed_only_in_its_own_block(self):
        found = self.usage(path_file="src/App/Work.cs", line=7, key=None)
        self.assertEqual([u.line for u in found.uses], [7, 8])            # never line 11, another method's `path`
        self.assertIn("File.Write", found.uses[1].calls)

    def test_iis_uses_the_aspnetcore_element(self):
        for key in ("aspNetCore@processPath", "aspNetCore@stdoutLogFile"):
            found = self.usage(path_file="src/App/web.config", line=8, key=key)
            self.assertEqual(found.found_by, "host")
            self.assertEqual([(u.file, u.line, u.used_by) for u in found.uses], [("src/App/web.config", 8, "IIS (ASP.NET Core Module)")])
            self.assertEqual(found.uses[0].as_dict(False)["usedBy"], "IIS (ASP.NET Core Module)")

    def test_an_environment_variable_a_library_reads_is_used_by_that_library(self):
        for key in ("ENTERPRISE_VAULT_SECRETS_DIR", "profiles:App:environmentVariables:ENTERPRISE_VAULT_SECRETS_DIR"):
            found = self.usage(path_file="src/App/web.config", line=15, key=key)
            self.assertEqual(found.found_by, "library")
            self.assertEqual([(u.file, u.line, u.used_by) for u in found.uses],
                             [("src/App/Program.cs", 3, "library: AddEnterpriseVaultSecrets()")])

    def test_an_environment_variable_nobody_reads_and_an_ordinary_key_stay_unused(self):
        self.assertEqual(self.usage(path_file="src/App/web.config", line=1, key="OTHER_SECRETS_DIR").uses, [])
        self.assertEqual(self.usage(path_file="src/App/appsettings.json", line=1, key="Storage:Root").uses, [])


DECISION_IDS = ["externalize-path-setting", "path-container-logging", "path-mount-network-storage"]


def row(value, file="src/a.json", line=1, path_type="WINDOWS_ABSOLUTE"):
    return pytypes.SimpleNamespace(id=uuid.uuid4(), original_value=value, file_path=file, line=line, path_type=path_type)


class LlmAnswerTests(unittest.TestCase):
    def test_the_categories_json_is_consistent(self):
        ids = types.category_ids()
        self.assertEqual(ids, ["CERTIFICATE", "SECRET_LOCATION", "CONFIGURATION", "LOGGING", "FILE_READ", "FILE_WRITE",
                               "FILE_EXCHANGE", "TEMPORARY", "LIBRARY", "EXECUTABLE", "APP_RUNTIME"])
        self.assertEqual(len(ids), 11)                                    # no User and no Review (25 Nov meeting)
        names = [c["name"] for c in types.categories()]
        self.assertFalse(any(n.endswith("Location") for n in names))           # short names, no "Location"
        for c in types.categories():                                      # what the code does, never how it is written
            for syntax in ("UNC", "FTP", "WebDAV", "DFS", "C:\\"):
                self.assertNotIn(syntax, c["description"], c["id"])
        self.assertTrue(all(c["recommendation"] for c in types.categories()))
        self.assertEqual(len(set(types.path_type_ids())), len(types.path_types()))
        self.assertEqual([s["id"] for s in types.catalogue()["statuses"]], list(types.STATUSES))

    def test_the_skill_has_the_llm_map_each_path_to_a_category_from_the_code(self):
        skill = llm.skill_text([("path-container-logging", "Log to the container's console", "Logs go to stdout.")])
        prompt = llm.prompt_text(["path-container-logging"])
        for category in types.categories():
            self.assertIn(f"`{category['id']}`", skill)
            self.assertIn(category["id"], prompt)
        self.assertNotIn(types.PENDING, skill)                         # not a category the LLM may answer
        for words in ("Read the code at the location", "code location", "Only a hint", "Context over names",
                      "One category per path", ".NET 10", "Linux", "Docker", "Not every path must change", "Retain",
                      "Read only", "Do not answer PASS, FAIL", "category", "actualUsage", "finding", "explanation",
                      "recommendedAction", "Target decisions", "recommendedTargetDecision", "targetDecisionReason",
                      "| `path-container-logging` | Log to the container's console | Logs go to stdout. |",
                      "A person makes the decision", "categoryReason", "A category is never how the path is written"):
            self.assertIn(words, skill)
        self.assertIn("among those its category allows in the skill's Categories table: path-container-logging.", prompt)
        self.assertIn("| `LOGGING` | Log |", skill)
        self.assertIn("| `path-container-logging` |", skill.split("| `LOGGING` | Log |")[1].split("\n")[0])
        self.assertIn("relative to this folder", prompt)            # the copy the agent opened; no workspace
        self.assertNotIn("workspace", prompt)
        for words in (".hardcoded-paths/answers.json", ".hardcoded-paths/evidence.json", "packId",
                      ".claude/skills/hardcoded-path-category/SKILL.md", ".github/skills/hardcoded-path-category/SKILL.md"):
            self.assertIn(words, prompt)
        for words in ("`packId`: copied unchanged", "`engine`: `github-copilot`", "`claude-code`", "`model`",
                      "`repositoryFolder`"):
            self.assertIn(words, skill)
        self.assertNotIn("repositoryPath", skill)
        self.assertNotIn("S3", skill)

    def test_a_valid_answer_is_matched_by_file_and_path(self):
        a, b = row(r"D:\Data\X1", "src/Api/appsettings.json"), row(r"D:\Data\X1", "src/Infra/Platform.cs")
        answer = {"categoryReason": "It writes files.", "actualUsage": "Upload folder", "finding": "f", "explanation": "e",
                  "recommendedAction": "r",
                  "recommendedTargetDecision": "path-mount-network-storage", "targetDecisionReason": "Files are written."}
        answers = {"answers": [
            dict(answer, path=r"D:\Data\X1", file="src\\Api\\appsettings.json", category="FILE_WRITE"),
            dict(answer, path=r"D:\Data\X1", file="src/Infra/Platform.cs", category="File Exchange")]}
        chosen = llm.check(json.dumps(answers), [[a], [b]], DECISION_IDS)
        self.assertEqual(chosen[0], ("FILE_WRITE", "Upload folder", "f", "e", "r", "path-mount-network-storage",
                                     "Files are written.", "It writes files."))
        self.assertEqual(chosen[1][0], "FILE_EXCHANGE")                # a category's name gives its id

    def test_an_invalid_answer_is_refused_whole(self):
        a = row(r"D:\Data\X1")
        good = {"path": r"D:\Data\X1", "file": "src/a.json", "category": "LOGGING", "categoryReason": "A logger writes there.",
                "actualUsage": "u", "finding": "f",
                "explanation": "e", "recommendedAction": "r", "recommendedTargetDecision": "path-container-logging",
                "targetDecisionReason": "Logs to stdout."}
        for bad, why in ((dict(good, category="Backup Directory"), "is not one of"),
                         (dict(good, category="PENDING"), "is not one of"),
                         (dict(good, suggestedCategory="LOGGING"), "must have exactly"),
                         ({k: v for k, v in good.items() if k != "category"}, "must have exactly"),
                         (dict(good, explanation=" "), "explanation is empty"),
                         (dict(good, finding="x" * 201), "finding is longer than 200"),
                         (dict(good, recommendedAction=["a"]), "recommendedAction must be text"),
                         (dict(good, recommendedTargetDecision="use-s3"), "recommendedTargetDecision 'use-s3' is not"),
                         (dict(good, recommendedTargetDecision="externalize-path-setting"), "what LOGGING allows"),
                         (dict(good, targetDecisionReason=""), "targetDecisionReason is empty"),
                         (dict(good, categoryReason=" "), "categoryReason is empty"),
                         ({k: v for k, v in good.items() if k != "recommendedTargetDecision"}, "must have exactly"),
                         (dict(good, path=r"\\other\x"), "matches 0")):
            with self.subTest(why=why), self.assertRaisesRegex(llm.Refused, why):
                llm.check(json.dumps({"answers": [bad]}), [[a]], DECISION_IDS)
        with self.assertRaisesRegex(llm.Refused, "a second answer"):
            llm.check(json.dumps({"answers": [good, good]}), [[a]], DECISION_IDS)
        with self.assertRaisesRegex(llm.Refused, "no answer for"):
            llm.check(json.dumps({"answers": []}), [[a]], DECISION_IDS)
        with self.assertRaisesRegex(llm.Refused, "not valid JSON"):
            llm.check("```json\nnope", [[a]], DECISION_IDS)

    def test_a_path_not_categorised_yet_is_reviewed_with_the_instruction_to_run_the_llm(self):
        verdict = validate.validate(category=types.PENDING, path_type="WINDOWS_ABSOLUTE")
        self.assertEqual(verdict.status, "REVIEW")
        self.assertIn("the workflow's LLM step", verdict.recommendation)
        self.assertEqual(types.display_names()[types.PENDING], "Not categorised yet")

    def test_the_same_path_twice_in_one_file_is_asked_about_once(self):
        a, b, c = row(r"D:\X", line=3), row(r"D:\X", line=9), row(r"D:\Y", line=4)
        self.assertEqual([[r.line for r in g] for g in llm.grouped([a, b, c])], [[3, 9], [4]])


class StepTests(unittest.TestCase):
    def test_the_step_s_result_line_reads_only_what_the_artifact_s_summary_holds(self):
        from app.steps.path_classification import exit_message

        summary = {"paths": 3, "byCategory": {"LOGGING": 1, "PENDING": 2}, "byStatus": {"REVIEW": 2, "FAIL": 1},
                   "byMethod": {"llm": 1, "pending": 2}}
        self.assertEqual(exit_message(summary), "Found 3 hardcoded path(s): 1 LOGGING, 2 PENDING. 2 not categorised "
                                                "yet: the step path-category-llm decides their category.")
        self.assertIn("Found 0 hardcoded path(s): none. 0 not categorised",
                      exit_message({"paths": 0, "byCategory": {}, "byStatus": {}, "byMethod": {}}))


class ElementTests(unittest.TestCase):
    """The element using a path: the class and the method each use sits in (Part D)."""

    CODE = """namespace X {
public sealed class FileLoggerProvider : ILoggerProvider
{
    private readonly FileLoggerSettings _settings;
    private readonly string _work = Path.Combine(Path.GetTempPath(), "x");
    public FileLoggerProvider(FileLoggerSettings settings)
    {
        _settings = settings;
    }
    internal void Write(string line)
    {
        if (string.IsNullOrWhiteSpace(_settings.Path))
        {
            return;
        }
        lock (_sync)
        {
            Directory.CreateDirectory(_settings.Path);
        }
    }
    public async Task InvokeAsync(HttpContext context) {
        var bytes = await File.ReadAllBytesAsync(_settings.FilePath);
    }
}
}""".splitlines()

    def at(self, text: str) -> str | None:
        from app.paths.usage import _method_at
        return _method_at(self.CODE, next(i for i, line in enumerate(self.CODE) if text in line))

    def test_each_use_is_in_its_method_or_constructor(self):
        self.assertEqual(self.at("_settings = settings"), "FileLoggerProvider")              # a constructor
        self.assertEqual(self.at("IsNullOrWhiteSpace(_settings.Path)"), "Write")            # Allman braces
        self.assertEqual(self.at("CreateDirectory(_settings.Path)"), "Write")               # inside lock { }
        self.assertEqual(self.at("ReadAllBytesAsync"), "InvokeAsync")                       # K&R braces
        self.assertIsNone(self.at("_work = Path.Combine"))                                  # a field: class level

    def test_the_work_list_names_each_element_once(self):
        from app.results.views import elements

        row = pytypes.SimpleNamespace(uses=[
            {"inClass": "FileLoggerProvider", "inMethod": "Write"}, {"inClass": "FileLoggerProvider", "inMethod": "Write"},
            {"inClass": "AccountsApiFactory", "inMethod": None}, {"inClass": None, "inMethod": None}])
        self.assertEqual(elements(row), ["FileLoggerProvider.Write()", "AccountsApiFactory"])

    def test_the_work_list_links_each_place_the_code_uses_a_config_path(self):
        from app.results.views import code_locations

        row = pytypes.SimpleNamespace(file_path="src/A/appsettings.json", line=7, uses=[
            {"file": "src/A/appsettings.json", "line": 7, "inClass": None, "inMethod": None},       # the path itself
            {"file": "src/A/FileLoggerProvider.cs", "line": 27, "inClass": "FileLoggerProvider", "inMethod": "Write"},
            {"file": "src/A/FileLoggerProvider.cs", "line": 27, "inClass": "FileLoggerProvider", "inMethod": "Write"},
            {"file": "src/A/FileLoggerProvider.cs", "line": 36, "inClass": "FileLoggerProvider", "inMethod": "Write"}])
        self.assertEqual(code_locations(row), [
            {"file": "src/A/FileLoggerProvider.cs", "line": 27, "element": "FileLoggerProvider.Write()"},
            {"file": "src/A/FileLoggerProvider.cs", "line": 36, "element": "FileLoggerProvider.Write()"}])
        code = pytypes.SimpleNamespace(file_path="src/A/Tmp.cs", line=5, uses=[
            {"file": "src/A/Tmp.cs", "line": 5, "inClass": "Tmp", "inMethod": "Run"}])                # a C# line: its method
        self.assertEqual(code_locations(code), [{"file": "src/A/Tmp.cs", "line": 5, "element": "Tmp.Run()"}])


class DecisionPerCategoryTests(unittest.TestCase):
    """One catalog item plus one category is one decision (Part I): the catalog's default per category, and the work
    list's item taking its occurrences from the hardcoded path analysis."""

    def test_the_categories_are_catalog_data_seeded_and_exported_with_the_decision_item(self):
        import yaml

        backend = types.FILE.resolve().parents[2]
        seed = yaml.safe_load((backend / "app/seed/data/catalog_items.yaml").read_text(encoding="utf-8"))
        items = seed["items"] if isinstance(seed, dict) else seed
        seeded = next(i for i in items if i["id"] == types.decision_item())["categories"]
        exported = yaml.safe_load((backend.parent / "catalog/items" / f"{types.decision_item()}.yaml")
                                  .read_text(encoding="utf-8"))["categories"]
        from app.items.schemas import checked_categories
        self.assertEqual(checked_categories(seeded), exported)            # as stored: every field, defaults filled
        self.assertEqual([c["id"] for c in seeded], types.category_ids())    # the factory default until refreshed
        self.assertNotIn("categories", types.catalogue())                     # no longer in path_categories.json
        with self.assertRaisesRegex(ValueError, "unique"):
            checked_categories([seeded[0], seeded[0]])
        with self.assertRaisesRegex(ValueError, "live resolutions: rewrite-linux-mount-path"):
            checked_categories([dict(seeded[0], resolutions=["rewrite-linux-mount-path"], default_resolution=None)],
                               {"path-secret-store"})
        with self.assertRaisesRegex(ValueError, "default_resolution must be one of its resolutions"):
            checked_categories([dict(seeded[0], default_resolution="path-object-storage")])

    def test_each_category_offers_only_its_relevant_options(self):
        import yaml

        backend = types.FILE.resolve().parents[2]
        seed = yaml.safe_load((backend / "app/seed/data/catalog_items.yaml").read_text(encoding="utf-8"))
        item = next(i for i in (seed["items"] if isinstance(seed, dict) else seed) if i["id"] == types.decision_item())
        live = [r["id"] for r in item["resolutions"] if r.get("status", "active") == "active"]
        self.assertNotIn("rewrite-linux-mount-path", live)                 # deprecated: one fixed path for another
        self.assertEqual(len(live), 8)
        offered = {c["id"]: types.allowed_decisions(c["id"], live) for c in item["categories"]}
        self.assertEqual(offered["CERTIFICATE"], ["path-secret-store"])
        self.assertEqual(offered["SECRET_LOCATION"], ["path-secret-store"])
        self.assertEqual(offered["LOGGING"], ["path-container-logging", "path-mount-network-storage"])
        self.assertEqual(offered["FILE_READ"], ["path-mount-network-storage", "path-object-storage"])   # two decisions
        self.assertEqual(offered["FILE_WRITE"], ["path-mount-network-storage", "path-object-storage"])
        self.assertEqual(offered["FILE_EXCHANGE"], ["path-mount-network-storage", "path-object-storage",
                                                    "path-file-transfer"])                         # or FTP
        self.assertEqual(offered["LIBRARY"], ["path-package-with-application"])        # one option
        self.assertTrue(all(len(v) <= 3 for v in offered.values()))
        self.assertEqual([c["id"] for c in item["categories"] if not types.decision_needed(c["id"])],
                         ["TEMPORARY", "APP_RUNTIME"])                    # no choice to make
        # Every category with a decision has a default (25 Nov review): its best option, listed first. It is the
        # lowest-impact one too, except Configuration, where externalizing beats packaging per-environment files.
        impact = {"none": 0, "low": 1, "medium": 2, "high": 3}
        level = {r["id"]: impact[r["consumer_impact"]] for r in item["resolutions"]}
        for c in item["categories"]:
            default = types.default_decision(c["id"])
            if types.decision_needed(c["id"]):
                self.assertEqual(default, offered[c["id"]][0], c["id"])
                if c["id"] != "CONFIGURATION":
                    self.assertEqual(level[default], min(level[r] for r in offered[c["id"]]), c["id"])
            else:
                self.assertIsNone(default, c["id"])
        self.assertEqual(types.default_decision("CERTIFICATE"), "path-secret-store")
        self.assertEqual(types.default_decision("FILE_READ"), "path-mount-network-storage")

    def test_the_decision_item_s_resolutions_are_seeded_exported_and_guided(self):
        import yaml

        backend = types.FILE.resolve().parents[2]                       # backend/app/paths/path_categories.json
        seed = yaml.safe_load((backend / "app/seed/data/catalog_items.yaml").read_text(encoding="utf-8"))
        items = seed["items"] if isinstance(seed, dict) else seed
        item = next(i for i in items if i["id"] == types.decision_item())
        seeded = {r["id"] for r in item["resolutions"]}
        exported = {r["id"] for r in yaml.safe_load(
            (backend.parent / "catalog/items" / f"{types.decision_item()}.yaml").read_text(encoding="utf-8"))["resolutions"]}
        self.assertEqual(seeded, exported)
        guidance = yaml.safe_load((backend / "app/seed/data/engine_guidance.yaml").read_text(encoding="utf-8"))
        guidance = (guidance.get("items") or guidance)[types.decision_item()]["resolutions"]
        self.assertEqual(set(guidance), seeded)                           # every resolution has engine guidance
        self.assertEqual(item["detection"]["occurrence_source"]["paths"], "hardcoded-paths")

    def test_the_work_item_s_occurrences_are_the_project_s_hardcoded_paths(self):
        from app.items.detection import ItemDetection
        from app.steps.item_detection import _detect

        detection = ItemDetection.model_validate({
            "match": {"any": [{"id": "w", "signal": {"name": "WINDOWS_PATH_LITERAL"}}]},
            "occurrence_source": {"signal": "WINDOWS_PATH_LITERAL", "paths": "hardcoded-paths",
                                  "group_by": "source_path_and_value"}}).model_dump(exclude_none=True)
        item = pytypes.SimpleNamespace(detection=detection, scope="occurrence")
        paths = [{"file_path": "src/Api/Tests.cs", "value": "Path.GetTempPath()", "certainty": "confirmed",
                  "evidence": [{"signal_name": "HARDCODED_PATH", "value": "Path.GetTempPath()", "line_start": 4,
                                "line_end": 4}]}]
        args = (item, {"WINDOWS_PATH_LITERAL"}, True, None, {}, {}, {})
        self.assertEqual(_detect(*args, paths), ("found", None, paths))   # no signal needed: the analysis decides
        self.assertEqual(_detect(*args, [])[0], "checked_absent")
        self.assertEqual(_detect(*args, None)[0], "checked_absent")       # not scanned: back to the signals


class ServiceTests(unittest.TestCase):
    """The repository's rows: written by a scan, categorised by the LLM and asked again after a rescan, the export,
    Copilot refused unless allowed, and the step path-category-llm that waits for the answers."""

    def setUp(self):
        from app.db import SessionLocal
        from app.repositories import service as repositories_service
        from app.repositories.schemas import RegisterLocalPathRequest
        from tests.support import CommittedTestEngagement

        self.db = SessionLocal()
        self.tmp = tempfile.TemporaryDirectory()
        self.test_engagement = CommittedTestEngagement(self.db)
        self.folder = Path(self.tmp.name) / "repo"
        self.folder.mkdir()
        write_repository(self.folder)
        self.repo = repositories_service.register_local_path(
            self.db, self.test_engagement.engagement, RegisterLocalPathRequest(source_type="local_path", local_path=str(self.folder)))
        self.db.commit()

    def tearDown(self):
        found = self.db.get(models.Repository, self.repo.id)
        if found is not None:
            self.db.delete(found)
        self.db.commit()
        self.test_engagement.remove()
        self.db.close()
        self.tmp.cleanup()

    def rows(self) -> dict[str, models.HardcodedPath]:
        return {f"{r.file_path}:{r.line}": r for r in self.db.query(models.HardcodedPath).filter_by(repository_id=self.repo.id)}

    def test_a_scan_writes_every_path_not_categorised_until_the_llm_runs(self):
        from app.paths import service

        artifact = service.classify_repository(self.db, self.repo)
        self.db.commit()
        rows = self.rows()
        self.assertEqual(len(rows), 6)
        self.assertEqual(artifact["summary"]["byCategory"], {types.PENDING: 6})
        self.assertEqual(artifact["summary"]["byStatus"], {"REVIEW": 6})
        self.assertEqual(set(artifact["paths"][0]), {"sourceFile", "detectedPath", "pathType", "category",
                                                     "actualUsage", "status", "recommendation"})
        self.assertEqual(artifact["paths"][0]["category"], "Not categorised yet")
        self.assertTrue(all(r.method == "pending" and r.rule_category for r in rows.values()))   # rules kept aside
        self.assertTrue(all(r.actual_usage for r in rows.values()))
        self.assertEqual(self.db.get(models.HardcodedPathScan, self.repo.id).paths_found, 6)
        from app.steps.path_classification import exit_message
        self.assertEqual(exit_message(artifact["summary"]),
                         "Found 6 hardcoded path(s): 6 PENDING. 6 not categorised yet: the step path-category-llm decides their category.")

    def test_the_table_and_its_counts_show_only_the_paths_the_code_uses(self):
        from app.paths import service
        from app.results.paging import PageParams
        from app.routers import paths as paths_router

        service.classify_repository(self.db, self.repo)
        self.db.commit()
        used = {(r.file_path, r.original_value) for r in self.rows().values() if r.uses}
        self.assertTrue(0 < len(used) < len(self.rows()))                  # the fixture has both kinds
        page = paths_router.list_hardcoded_paths(self.repo.id, PageParams(q="", offset=0, limit=50), category=None,
                                                 status=None, db=self.db)
        self.assertEqual({(i["sourceFile"], i["detectedPath"]) for i in page.items}, used)
        self.assertEqual(page.total, len(used))
        self.assertTrue(all(i["codeLocations"] for i in page.items))
        summary = paths_router.get_summary(self.repo.id, db=self.db)
        self.assertEqual(summary.total, len(used))
        self.assertEqual(sum(summary.byCategory.values()), len(used))

    def test_the_llm_decides_the_category_and_a_rescan_asks_again_from_scratch(self):
        from app.paths import service

        service.classify_repository(self.db, self.repo)
        groups = llm.waiting(self.db, self.repo.id)
        self.assertEqual(len(groups), 4)          # every path the code uses; never D:\Data\X1 or the pipe, used nowhere
        answers = {"packId": llm.pack_id(groups), "engine": "claude-code", "model": "claude-x",
                   "answers": [{"path": g[0].original_value, "file": g[0].file_path, "category": "FILE_WRITE",
                                "categoryReason": "The code writes files there.",
                                "actualUsage": "Files are kept there", "finding": f"Finding {i}",
                                "explanation": "No drive letter in a Linux container.",
                                "recommendedAction": "Move the location to configuration.",
                                "recommendedTargetDecision": "path-mount-network-storage",
                                "targetDecisionReason": "The application writes files there."}
                               for i, g in enumerate(groups)]}
        export_folder = self.folder.parent / "export"
        export_folder.mkdir()
        (export_folder / "usage.json").write_text(json.dumps({"estimate": {"inputTokens": 10, "outputTokens": None}}),
                                                  encoding="utf-8")
        answers_file = export_folder / "answers.json"
        answers_file.write_text(json.dumps(answers), encoding="utf-8")
        self.assertEqual(llm.import_answers(self.db, self.repo, answers_file), {"FILE_WRITE": 4})
        self.db.commit()
        usage = json.loads((export_folder / "usage.json").read_text(encoding="utf-8"))
        self.assertGreater(usage["estimate"]["outputTokens"], 0)
        imported = usage["imports"][0]                                    # who answered, and when (guard D)
        self.assertEqual((imported["engine"], imported["model"], imported["paths"], imported["packId"]),
                         ("claude-code", "claude-x", 4, llm.pack_id(groups)))
        self.assertEqual(len(imported["sha256"]), 64)
        answered = self.rows()["src/Api/appsettings.json:3"]
        self.assertEqual((answered.category, answered.method, answered.actual_usage, answered.status,
                          answered.rule_category), ("FILE_WRITE", "llm", "Files are kept there", "FAIL", "FILE_READ"))
        self.assertEqual(answered.llm_category_reason, "The code writes files there.")
        self.assertEqual((answered.llm_explanation, answered.llm_action, answered.llm_target_decision,
                          answered.llm_target_decision_reason),
                         ("No drive letter in a Linux container.", "Move the location to configuration.",
                          "path-mount-network-storage", "The application writes files there."))
        self.assertEqual({r.method for r in self.rows().values() if r.uses}, {"llm"})
        self.assertEqual(self.rows()["src/Api/appsettings.json:11"].method, "pending")   # unused: never asked
        service.classify_repository(self.db, self.repo)                   # a rescan starts from scratch
        self.db.commit()
        self.assertEqual(len(llm.waiting(self.db, self.repo.id)), 4)
        self.assertEqual({r.method for r in self.rows().values()}, {"pending"})

    def test_the_existing_scanner_s_paths_are_reused_and_patterns_only_add_to_them(self):
        from app.paths import service

        self.db.add(models.FingerprintSignal(
            repository_id=self.repo.id, signal_name="WINDOWS_PATH_LITERAL", signal_category="HOSTING_INDICATOR",
            signal_type="LITERAL", value=r"C:\App\Content\terms.pdf", source_type="CONFIGURATION",
            source_path="src/Api/appsettings.json", evidence=[{"lineStart": 3, "lineEnd": 3, "member": "Content:FilePath",
                                                                "matchedValue": r"C:\App\Content\terms.pdf"}],
            extractor="PathLiteralExtractor", extraction_confidence=1.0))
        self.db.commit()
        found = service.detect_paths(self.db, self.folder, self.repo.id)
        by_place = {(f.file, f.line): f.detected_by for f in found}
        self.assertEqual(by_place[("src/Api/appsettings.json", 3)], "scanner")
        self.assertEqual(by_place[("src/Api/appsettings.json", 7)], "pattern")
        self.assertEqual(len(found), 6)                                   # the scanner's path is not found twice

    def test_export_sends_every_path_s_code_location_and_estimates_its_tokens(self):
        from app.engine import boundary
        from app.paths import service

        service.classify_repository(self.db, self.repo)
        self.test_engagement.engagement.engine_allowlist = [boundary._entry("github-copilot", None)]
        self.db.commit()
        out = self.folder.parent / "export"
        self.assertEqual(llm.export(self.db, self.repo, out), 4)       # the paths the code uses (guard B)
        evidence = json.loads((out / "evidence.json").read_text(encoding="utf-8"))
        self.assertEqual((evidence["target"], Path(evidence["repositoryFolder"]), len(evidence["paths"])),
                         (llm.TARGET, self.folder.resolve(), 4))          # the command line's export: no copy
        self.assertEqual(evidence["packId"], llm.pack_id(llm.waiting(self.db, self.repo.id)))
        first = evidence["paths"][0]
        self.assertEqual(set(first), {"path", "file", "lines", "pathType", "configurationKey", "codeName", "codeHint",
                                      "uses"})                            # no rule category: the LLM decides
        self.assertIn(f"{first['lines'][0]}: ", "\n".join(first["codeHint"]))
        self.assertTrue(any(u["codeHint"] for p in evidence["paths"] for u in p["uses"]))
        self.assertEqual(list(out.glob("*.code-workspace")), [])           # no workspace (2 Dec review)
        usage = json.loads((out / "usage.json").read_text(encoding="utf-8"))
        self.assertGreater(usage["estimate"]["inputTokens"], usage["estimate"]["evidenceSkillPromptTokens"])
        self.assertIsNone(usage["estimate"]["outputTokens"])
        self.assertIn("before", usage["githubPremiumRequests"])
        self.assertIn("input", usage["vsCodeSessionTokens"])
        skill = (out / ".github" / "skills" / llm.SKILL_NAME / "SKILL.md").read_text(encoding="utf-8")
        self.assertIn("| `path-container-logging` | Log to the container's console |", skill)   # from the catalog
        self.assertEqual((out / ".claude" / "skills" / llm.SKILL_NAME / "SKILL.md").read_text(encoding="utf-8"), skill)
        self.assertTrue((out / "PROMPT.txt").is_file())
        runbook = (out / "RUNBOOK-github-copilot.md").read_text(encoding="utf-8")
        self.assertIn("Open this folder, and only this folder", runbook)
        self.assertNotIn("code-workspace", runbook)
        self.assertIn("Check for answers", runbook)
        self.assertFalse((out / "RUNBOOK-claude-code.md").exists())       # Claude Code is not allowed here
        self.assertEqual(usage["engines"], ["github-copilot"])

    def test_the_pack_is_prepared_and_never_raises(self):
        from app.engine import boundary
        from app.paths import service

        service.classify_repository(self.db, self.repo)
        out = self.folder.parent / "llm"
        with mock.patch.object(llm, "folder", return_value=out):
            self.test_engagement.engagement.engine_allowlist = []
            self.db.commit()
            refused = llm.prepare(self.db, self.repo)                   # not allowed: said, never raised
            self.assertEqual(refused["state"], "not-allowed")
            self.assertIn("GitHub Copilot or Claude Code", refused["message"])
            self.test_engagement.engagement.engine_allowlist = [boundary._entry("claude-code", None)]
            self.db.commit()
            ready = llm.prepare(self.db, self.repo)
            self.assertEqual((ready["state"], ready["paths"]), ("prepared", 4))
            self.assertTrue((out / "RUNBOOK-claude-code.md").is_file())
            self.assertNotIn("--add-dir", (out / "RUNBOOK-claude-code.md").read_text(encoding="utf-8"))
            written = (out / "evidence.json").stat().st_mtime_ns
            self.assertEqual(llm.prepare(self.db, self.repo)["packId"], ready["packId"])
            self.assertEqual((out / "evidence.json").stat().st_mtime_ns, written)   # same paths: the pack is kept
            with mock.patch.object(llm, "export", side_effect=OSError("disk full")):
                (out / "evidence.json").unlink()
                broken = llm.prepare(self.db, self.repo)
            self.assertEqual((broken["state"], broken["message"]), ("error", "OSError: disk full"))

    def _step_context(self, work: Path, wait_days=None):
        from app.config import settings
        from app.workflow.contract import StepContext

        (work / "out").mkdir(parents=True, exist_ok=True)
        return StepContext(step_name="path-category-llm", step_version="1.0.0", job_name="phase0-repository-discovery",
                           job_execution_id=str(uuid.uuid4()), step_execution_id=str(uuid.uuid4()), attempt=1,
                           parameters={"repository_id": str(self.repo.id)},
                           config={"wait_days": wait_days} if wait_days else {}, inputs={}, job_context={},
                           step_context={}, working_dir=str(work), output_dir=str(work / "out"),
                           database_url=settings.database_url)

    def test_the_llm_step_prepares_the_runbook_waits_for_the_answers_and_completes_with_them(self):
        from app.engine import boundary
        from app.paths import service
        from app.steps import path_category_llm as step

        service.classify_repository(self.db, self.repo)
        self.test_engagement.engagement.engine_allowlist = [boundary._entry("claude-code", None)]
        self.db.commit()
        from app.config import settings

        runs, work = self.folder.parent / "runs", self.folder.parent / "work"
        original = {p.relative_to(self.folder): p.read_bytes() for p in self.folder.rglob("*") if p.is_file()}
        with mock.patch.object(settings, "runs_dir", str(runs)):
            out = llm.folder(self.repo)
            llm.copy_code(self.repo)                                           # an earlier run's copy, and answers
            (out / llm.ANSWERS).write_text("{}", encoding="utf-8")
            (out.parent / "leftover.txt").write_text("from an earlier run", encoding="utf-8")
            started = step.run(self._step_context(work, wait_days=5))
            self.assertEqual(started.exit_status, "WAITING")
            self.assertIn("4 path(s)", started.exit_message)
            copy = out.parent                                                  # 2 Dec review: a copy in the run folder
            self.assertEqual(copy, runs / "hardcoded-path-testing" / self.repo.slug / self.folder.name)
            self.assertIn(str(copy), started.exit_message)
            self.assertTrue((copy / "src" / "Api" / "appsettings.json").is_file())          # the code, copied
            self.assertFalse((copy / "leftover.txt").exists())                 # every scan: a fresh copy
            self.assertTrue((copy / ".github" / "skills" / llm.SKILL_NAME / "SKILL.md").is_file())
            self.assertTrue((copy / ".claude" / "skills" / llm.SKILL_NAME / "SKILL.md").is_file())
            self.assertTrue((out / "RUNBOOK-claude-code.md").is_file())       # the step creates the runbook
            self.assertFalse((out / llm.ANSWERS).exists())
            self.assertEqual(len(list((llm.work_folder(self.repo) / "previous").glob("*-answers.json"))), 1)
            self.assertEqual(list(copy.parent.glob("*.code-workspace")) + list(out.glob("*.code-workspace")), [])
            # The repository itself is never touched: no pack, no skill, nothing changed.
            self.assertEqual({p.relative_to(self.folder): p.read_bytes() for p in self.folder.rglob("*") if p.is_file()},
                             original)
            # The prompt names no absolute path: the code and the answers are relative to the folder opened.
            prompt = (out / "PROMPT.txt").read_text(encoding="utf-8")
            for absolute in (str(runs), str(self.folder), str(copy), ":\\"):
                self.assertNotIn(absolute, prompt)
            self.assertIn(".hardcoded-paths/evidence.json", prompt)
            self.assertIn(".hardcoded-paths/answers.json", prompt)
            evidence = json.loads((out / "evidence.json").read_text(encoding="utf-8"))
            self.assertEqual(evidence["repositoryFolder"], ".")
            runbook = (out / "RUNBOOK-claude-code.md").read_text(encoding="utf-8")
            self.assertIn(f'cd "{copy}"', runbook)
            self.assertNotIn("--add-dir", runbook)
            self.assertNotIn(str(self.folder.resolve()), runbook)
            self.assertEqual(json.loads((work / step.WAIT_FILE).read_text(encoding="utf-8"))["waitDays"], 5)
            job = pytypes.SimpleNamespace(job_instance_id=None)
            waiting = pytypes.SimpleNamespace(working_dir=str(work))
            instance = pytypes.SimpleNamespace(parameters={"repository_id": str(self.repo.id)})
            real_get = self.db.get
            with mock.patch.object(self.db, "get", side_effect=lambda model, key: instance
                                   if model is models.WfJobInstance else real_get(model, key)):
                self.assertIsNone(step.poll(self.db, job, waiting))           # no answers yet: still waiting
                groups = llm.waiting(self.db, self.repo.id)
                (out / llm.ANSWERS).write_text(json.dumps({
                    "packId": llm.pack_id(groups), "engine": "claude-code", "model": "claude-x",
                    "answers": [{"path": g[0].original_value, "file": g[0].file_path, "category": "FILE_WRITE",
                                 "categoryReason": "The code writes files there.",
                                 "actualUsage": "Files are kept there", "finding": f"Finding {i}",
                                 "explanation": "No drive letter in a Linux container.",
                                 "recommendedAction": "Move the location to configuration.",
                                 "recommendedTargetDecision": "path-mount-network-storage",
                                 "targetDecisionReason": "The application writes files there."}
                                for i, g in enumerate(groups)]}), encoding="utf-8")
                done = step.poll(self.db, job, waiting)
                self.assertIsNotNone(done, json.loads((out / llm.LAST_CHECK).read_text(encoding="utf-8"))["message"]
                                     if (out / llm.LAST_CHECK).is_file() else "answers not read")
            self.assertTrue(copy.is_dir())                    # answers read from the copy; the copy is kept
        self.assertEqual((done.exit_status, done.metrics.write_count), ("COMPLETED", 4))
        artifact = json.loads((work / "out" / "path-category-mapping.json").read_text(encoding="utf-8"))
        self.assertEqual((artifact["state"], artifact["byCategory"]), ("answered", {"FILE_WRITE": 4}))
        self.assertEqual({r.method for r in self.rows().values() if r.uses}, {"llm"})

    def test_the_llm_step_continues_without_answers_when_the_wait_runs_out(self):
        from app.engine import boundary
        from app.paths import service
        from app.steps import path_category_llm as step

        service.classify_repository(self.db, self.repo)
        self.test_engagement.engagement.engine_allowlist = [boundary._entry("claude-code", None)]
        self.db.commit()
        from app.config import settings

        work = self.folder.parent / "work"
        with mock.patch.object(settings, "runs_dir", str(self.folder.parent / "runs")):
            self.assertEqual(step.run(self._step_context(work)).exit_status, "WAITING")
            wait = json.loads((work / step.WAIT_FILE).read_text(encoding="utf-8"))
            wait["until"] = "2000-01-01T00:00:00+00:00"
            (work / step.WAIT_FILE).write_text(json.dumps(wait), encoding="utf-8")
            instance = pytypes.SimpleNamespace(parameters={"repository_id": str(self.repo.id)})
            real_get = self.db.get
            with mock.patch.object(self.db, "get", side_effect=lambda model, key: instance
                                   if model is models.WfJobInstance else real_get(model, key)):
                done = step.poll(self.db, pytypes.SimpleNamespace(job_instance_id=None),
                                 pytypes.SimpleNamespace(working_dir=str(work)))
        self.assertEqual((done.exit_status, done.metrics.write_count), ("COMPLETED", 0))
        self.assertIn("continued without the categories", done.exit_message)
        artifact = json.loads((work / "out" / "path-category-mapping.json").read_text(encoding="utf-8"))
        self.assertEqual((artifact["state"], artifact["byCategory"]), ("timed-out", {}))
        self.assertEqual({r.method for r in self.rows().values()}, {"pending"})

    def test_the_llm_step_does_not_wait_when_nothing_is_asked(self):
        from app.steps import path_category_llm as step

        out, work = self.folder.parent / "llm", self.folder.parent / "work"
        with mock.patch.object(llm, "folder", return_value=out):              # not scanned: no path at all
            done = step.run(self._step_context(work))
        self.assertEqual(done.exit_status, "COMPLETED")
        self.assertIn("nothing to ask", done.exit_message)

    def test_the_llm_mapping_s_status_check_for_answers_and_prepare_again(self):
        from app.auth import policy
        from app.engine import boundary
        from app.paths import service
        from app.routers import paths as paths_router

        service.classify_repository(self.db, self.repo)
        self.test_engagement.engagement.engine_allowlist = [boundary._entry("claude-code", None)]
        self.db.commit()
        from app.config import settings

        with mock.patch.object(settings, "runs_dir", str(self.folder.parent / "runs")):
            out = llm.folder(self.repo)                     # .hardcoded-paths/ in the copy of the code
            status = paths_router.get_llm_status(self.repo.id, db=self.db)
            self.assertEqual((status["state"], status["waiting"], status["mapped"]), ("not-prepared", 4, 0))
            self.assertEqual((status["runbooks"], status["prompt"]), ({}, None))
            status = paths_router.prepare_llm(self.repo.id, db=self.db)
            self.assertEqual((status["state"], status["engines"], list(status["runbooks"])),
                             ("waiting", ["claude-code"], ["claude-code"]))
            self.assertIn("answers.json", status["prompt"])
            self.assertIn("Create .hardcoded-paths/answers.json", status["prompt"])     # relative: no fixed path
            self.assertNotIn(str(out), status["prompt"])
            self.assertIn(f"copy of the repository {self.repo.name}", status["prompt"])
            self.assertIn(".hardcoded-paths/evidence.json lists 4 path(s)", status["prompt"])
            self.assertEqual(status["answersFile"], str(out / "answers.json"))
            self.assertEqual(status["codeFolder"], str(out.parent))          # the copy: the one folder to open

            nothing = paths_router.sync_llm(self.repo.id, db=self.db)
            self.assertEqual(nothing["result"], "no-answers")

            groups = llm.waiting(self.db, self.repo.id)
            answers = {"packId": "000000000000", "engine": "claude-code", "model": "claude-x", "answers": [
                {"path": g[0].original_value, "file": g[0].file_path, "category": "FILE_WRITE", "categoryReason": "c",
                 "actualUsage": "u", "finding": "f", "explanation": "e", "recommendedAction": "r",
                 "recommendedTargetDecision": "path-mount-network-storage", "targetDecisionReason": "t"}
                for g in groups]}
            (out / "answers.json").write_text(json.dumps(answers), encoding="utf-8")
            self.assertEqual(paths_router.get_llm_status(self.repo.id, db=self.db)["state"], "answers-new")
            refused = paths_router.sync_llm(self.repo.id, db=self.db)
            self.assertEqual((refused["result"], refused["status"]["state"]), ("refused", "refused"))
            self.assertIn("earlier prompt", refused["message"])
            self.assertFalse(refused["status"]["lastCheck"]["ok"])
            self.assertEqual(paths_router.sync_llm(self.repo.id, db=self.db)["result"], "unchanged")  # not read again
            self.assertEqual({r.method for r in self.rows().values()}, {"pending"})                  # nothing recorded

            answers["packId"] = llm.pack_id(groups)
            (out / "answers.json").write_text(json.dumps(answers), encoding="utf-8")
            imported = paths_router.sync_llm(self.repo.id, db=self.db)
            self.assertEqual((imported["result"], imported["counts"]), ("imported", {"FILE_WRITE": 4}))
            self.assertEqual((imported["status"]["state"], imported["status"]["waiting"], imported["status"]["mapped"]),
                             ("all-mapped", 0, 4))
            self.assertEqual((imported["status"]["lastImport"]["engine"], imported["status"]["lastImport"]["model"]),
                             ("claude-code", "claude-x"))
            self.assertEqual(paths_router.sync_llm(self.repo.id, db=self.db)["result"], "unchanged")  # imported once

            self.test_engagement.engagement.engine_allowlist = []
            self.db.commit()
            self.assertEqual(paths_router.get_llm_status(self.repo.id, db=self.db)["state"], "not-allowed")
        for route in ("/api/repositories/{repository_id}/hardcoded-paths/llm/sync",
                      "/api/repositories/{repository_id}/hardcoded-paths/llm/prepare",
                      "/api/repositories/{repository_id}/hardcoded-paths/llm/open-vscode"):
            self.assertEqual(policy.RULES[("POST", route)], policy.OWNER)       # the owner's, on its own machine
            self.assertIn(("POST", route), policy.ON_ITS_MACHINE)

    def test_open_in_vs_code_opens_only_the_copy_of_the_code(self):
        from fastapi import HTTPException
        from app import editors
        from app.config import settings
        from app.engine import boundary
        from app.paths import service
        from app.routers import paths as paths_router

        service.classify_repository(self.db, self.repo)
        self.test_engagement.engagement.engine_allowlist = [boundary._entry("github-copilot", None)]
        self.db.commit()
        with mock.patch.object(settings, "runs_dir", str(self.folder.parent / "runs")):
            with self.assertRaises(HTTPException) as refused:                  # no copy yet
                paths_router.open_llm_workspace(self.repo.id, db=self.db)
            self.assertEqual(refused.exception.status_code, 409)
            llm.prepare(self.db, self.repo, force=True)
            copy = llm.folder(self.repo).parent
            with mock.patch.object(editors.shutil, "which", return_value=r"C:\VS Code\bin\code.cmd"), \
                    mock.patch.object(editors.subprocess, "Popen") as popen:
                opened = paths_router.open_llm_workspace(self.repo.id, db=self.db)
            self.assertEqual(opened["opened"], True)
            self.assertEqual(popen.call_args.args[0], [r"C:\VS Code\bin\code.cmd", str(copy)])   # never the repository
            with mock.patch.object(editors.shutil, "which", return_value=None), \
                    self.assertRaises(HTTPException) as missing:
                paths_router.open_llm_workspace(self.repo.id, db=self.db)
            self.assertIn("not installed", str(missing.exception.detail))
            # Prepare the prompt again keeps the copy and an answers file already in it; a rescan replaces both.
            (llm.folder(self.repo) / llm.ANSWERS).write_text("{}", encoding="utf-8")
            paths_router.prepare_llm(self.repo.id, db=self.db)
            self.assertTrue((llm.folder(self.repo) / llm.ANSWERS).is_file())
            llm.prepare(self.db, self.repo, force=True)
            self.assertFalse((llm.folder(self.repo) / llm.ANSWERS).exists())

    def test_the_copy_is_made_only_in_the_run_folder_and_never_over_a_folder_it_did_not_make(self):
        from app.config import settings

        runs = self.folder.parent / "runs"
        with mock.patch.object(settings, "runs_dir", str(runs)):
            stranger = llm.folder(self.repo).parent
            stranger.mkdir(parents=True)
            (stranger / "mine.txt").write_text("someone's work", encoding="utf-8")
            with self.assertRaises(llm.NotCopied):                            # not the platform's copy: kept
                llm.copy_code(self.repo)
            self.assertTrue((stranger / "mine.txt").is_file())
            (stranger / "mine.txt").unlink()
            stranger.rmdir()
            with mock.patch.object(llm, "folder", return_value=self.folder / llm.PACK_DIR), \
                    self.assertRaises(llm.NotCopied):                          # the repository itself: never
                llm.copy_code(self.repo)
            copy = llm.copy_code(self.repo)
            source = json.loads((copy / llm.PACK_DIR / llm.SOURCE).read_text(encoding="utf-8"))
            self.assertEqual(Path(source["copiedFrom"]), self.folder)
            self.assertFalse((self.folder / llm.PACK_DIR).exists())

    def test_answers_to_an_earlier_prompt_or_without_engine_and_model_are_refused(self):
        from app.paths import service

        service.classify_repository(self.db, self.repo)
        groups = llm.waiting(self.db, self.repo.id)
        one = {"path": groups[0][0].original_value, "file": groups[0][0].file_path, "category": "LOGGING",
               "categoryReason": "c", "actualUsage": "u", "finding": "f", "explanation": "e",
               "recommendedAction": "r", "recommendedTargetDecision": "path-container-logging",
               "targetDecisionReason": "t"}
        good = {"packId": llm.pack_id(groups), "engine": "github-copilot", "model": "gpt-x", "answers": [one]}
        for bad, why in ((dict(good, packId="000000000000"), "earlier prompt"),
                         ({k: v for k, v in good.items() if k != "packId"}, "earlier prompt"),
                         (dict(good, engine="devin"), "engine 'devin' is not one of"),
                         (dict(good, model=" "), "model is missing"),
                         (dict(good, model="github-copilot"), "is the tool, not the model"),
                         (dict(good, extra=1), "unknown field")):
            with self.subTest(why=why), self.assertRaisesRegex(llm.Refused, why):
                llm.check(json.dumps(bad), groups, DECISION_IDS, pack=llm.pack_id(groups))

    def test_a_category_has_no_decision_until_the_engagement_records_one_and_a_path_may_have_its_own(self):
        from app.paths import decisions

        engagement_id = self.test_engagement.engagement.id
        types.refresh(self.db)
        by_category, by_path = decisions.for_engagement(self.db, engagement_id)
        self.assertEqual({c for c, d in by_category.items() if d.source == "none"}, {"TEMPORARY", "APP_RUNTIME"})
        self.assertTrue(all(d.source == "default" for c, d in by_category.items()
                            if c not in ("TEMPORARY", "APP_RUNTIME")))           # the default until someone decides
        self.assertEqual(by_category["FILE_READ"].resolution_name, "Mount network storage")
        self.assertEqual(by_path, {})
        item = types.decision_item()
        self.db.add_all([
            models.EngagementDecision(id=uuid.uuid4(), engagement_id=engagement_id, item_id=item, category="LOGGING",
                                      resolution_id="path-container-logging", rationale="Logs to stdout",
                                      status="approved", approver_name="Avinash"),
            models.EngagementDecision(id=uuid.uuid4(), engagement_id=engagement_id, item_id=item, category="LOGGING",
                                      path_file="src/web.config", path_value=r"C:\logs\stdout",
                                      resolution_id="path-retain-runtime", status="pending")])
        self.db.commit()
        try:
            by_category, by_path = decisions.for_engagement(self.db, engagement_id)
            logging = by_category["LOGGING"]
            self.assertEqual((logging.resolution_name, logging.source, logging.status, logging.approver_name),
                             ("Log to the container's console", "category", "approved", "Avinash"))
            own = decisions.target(by_category, by_path, "src/web.config", r"C:\logs\stdout", "LOGGING")
            self.assertEqual((own.resolution_id, own.source, own.status), ("path-retain-runtime", "path", "pending"))
            other = decisions.target(by_category, by_path, "src/appsettings.json", r"C:\logs", "LOGGING")
            self.assertEqual(other.resolution_id, "path-container-logging")   # the category's
            self.assertEqual(decisions.target(by_category, by_path, "x", "y", "TEMPORARY").source, "none")
            self.assertEqual(decisions.target(by_category, by_path, "x", "y", "FILE_WRITE").source, "default")
            from app.items import coupling                                     # not the item's own decision
            self.assertIsNone(coupling.live_decision(self.db, engagement_id, item))
        finally:
            self.db.query(models.EngagementDecision).filter_by(engagement_id=engagement_id).delete()
            self.db.commit()

    def test_a_category_decision_takes_only_the_category_s_options_and_none_where_none_is_needed(self):
        from fastapi import HTTPException, Response
        from app.items import schemas as item_schemas
        from app.routers import item_decisions

        engagement_id, item = self.test_engagement.engagement.id, types.decision_item()

        def decide(category, resolution_id):
            return item_decisions.upsert_item_decision(
                engagement_id, item, item_schemas.EngagementDecisionUpsert(resolution_id=resolution_id, rationale="r"),
                Response(), db=self.db, category=category, if_match="0")

        for category, resolution_id, code in (("LOGGING", "externalize-path-setting", "RESOLUTION_NOT_FOR_CATEGORY"),
                                              ("TEMPORARY", "path-retain-runtime", "NO_DECISION_NEEDED")):
            with self.subTest(category=category), self.assertRaises(HTTPException) as ctx:
                decide(category, resolution_id)
            self.assertEqual(ctx.exception.status_code, 422)
            self.assertIn(code, str(ctx.exception.detail))
        try:
            self.assertEqual(decide("LOGGING", "path-container-logging").category, "LOGGING")
            # Approved: "lowest impact" is judged among the category's options, so the console log (low) needs no
            # forcing perspective although the item also offers "Package with the application" (none).
            approved = item_decisions.upsert_item_decision(
                engagement_id, item, item_schemas.EngagementDecisionUpsert(
                    resolution_id="path-container-logging", rationale="r", status="approved", approver_name="Avinash",
                    decision_date="2026-11-26"),
                Response(), db=self.db, category="LOGGING", if_match="1")
            self.assertEqual(approved.status, "approved")
        finally:
            self.db.query(models.EngagementDecision).filter_by(engagement_id=engagement_id, item_id=item).delete()
            self.db.commit()

    def test_the_work_list_shows_each_path_s_category_and_decision(self):
        from app.paths import service, types as path_types
        from app.results.views import _path_categories

        service.classify_repository(self.db, self.repo)
        self.db.commit()
        self.assertIsNone(_path_categories(self.db, self.repo.id, "serilog-file-sink"))
        add = _path_categories(self.db, self.repo.id, path_types.decision_item())
        row = next(iter(self.rows().values()))
        shown = add({"filePath": row.file_path, "value": row.original_value, "line": row.line})
        self.assertEqual((shown["category"], shown["categoryName"], shown["decision"]),
                         (types.PENDING, "Not categorised yet", None))
        self.assertEqual(add({"filePath": "elsewhere", "value": "x"}), {"filePath": "elsewhere", "value": "x"})

    def test_export_is_refused_unless_the_engagement_allows_github_copilot(self):
        from app.paths import service

        service.classify_repository(self.db, self.repo)
        self.test_engagement.engagement.engine_allowlist = []
        self.db.commit()
        with self.assertRaisesRegex(llm.Refused, "allowlist is empty"):
            llm.export(self.db, self.repo, self.folder.parent / "export")
        self.assertFalse((self.folder.parent / "export").exists())


if __name__ == "__main__":
    unittest.main()
