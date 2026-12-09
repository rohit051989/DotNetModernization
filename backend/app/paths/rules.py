"""Classification (docs/38-PATH-CLASSIFICATION.md Part D): a hardcoded path's actual usage, and the rules' own
category (kept for comparison only: the category shown is the LLM's, app.paths.llm), from how the application uses it: the file calls on it (app.paths.usage), the configuration key or C# name holding it, its
path type and its file type. Validation (PASS / FAIL / REVIEW) is separate: app.paths.validate.

Names are evidence only where they are specific (a `Logging` key, a `Temp` setting); a folder name in the path alone
(`Archive`, `Logs`) never decides. Where one path is used for several purposes, every usage is listed and the
category is REVIEW rather than one of them. Where nothing proves the purpose, the category is REVIEW (method
`review`), for the LLM step (app.paths.llm).

Words are compared whole, after splitting camelCase, snake_case and separators (`Logging:File:Path` is
`logging file path`; `log` matches, `login` does not).
"""
import re
from dataclasses import dataclass
from pathlib import PurePosixPath, PureWindowsPath

from app.paths.types import REVIEW

SECRET_WORDS = {"secret", "secrets", "vault", "cert", "certs", "certificate", "certificates", "keystore", "keyvault",
                "privatekey", "pfx"}
CERT_WORDS = {"cert", "certs", "certificate", "certificates", "keystore", "privatekey", "pfx"}   # the rest: secrets
LOG_WORDS = {"log", "logs", "logging", "logger", "loggers", "logfile", "logdir", "logpath", "stdout", "audit"}
TEMP_WORDS = {"temp", "tmp", "scratch", "tempdir", "temppath", "tempfolder"}
CERT_EXT = {".pfx", ".p12", ".pem", ".key", ".cer", ".crt", ".snk", ".jks"}
CONFIG_EXT = {".json", ".config", ".xml", ".ini", ".yaml", ".yml", ".properties", ".settings"}
CONTENT_EXT = {".pdf", ".doc", ".docx", ".dotx", ".html", ".htm", ".rtf", ".xslt", ".xsl", ".png", ".jpg", ".jpeg",
               ".gif", ".svg", ".ico", ".css", ".js", ".woff", ".woff2", ".ttf", ".txt", ".csv", ".xlsx", ".xls"}
LIBRARY_EXT = {".dll", ".so", ".dylib"}
NETWORK_TYPES = {"UNC", "ADMIN_SHARE", "WEBDAV", "UNC_FILE_URI", "FTP_URI", "SFTP_URI", "CLOUD_STORAGE_URI", "HTTP_URI"}
USER_FOLDERS = {"userprofile", "mydocuments", "personal", "applicationdata", "localapplicationdata", "desktop",
                "desktopdirectory", "favorites", "mypictures", "mymusic", "myvideos", "recent", "startmenu", "templates",
                "cookies", "history", "internetcache", "sendto"}
USER_VARIABLES = {"USERPROFILE", "APPDATA", "LOCALAPPDATA", "HOMEDRIVE", "HOMEPATH"}

# What each file call does, in words, for the Actual Usage field.
CALL_WORDS = {
    "File.Read": "file read", "File.Exists": "existence check", "Directory.List": "folder listing",
    "StreamReader": "stream read", "PhysicalFile": "file served", "Load": "file load", "FileMode.Open": "file open",
    "File.Write": "file write", "File.Copy": "file copy or move", "Directory.Create": "folder creation",
    "StreamWriter": "stream write", "FileMode.Create": "file create", "Save": "save", "File.Delete": "file delete",
    "X509 load": "X509 certificate loading", "Process.Start": "process start", "Assembly.Load": "assembly loading",
    "NativeLibrary.Load": "native library loading", "DllImport": "native library import",
}
WRITES = {"File.Write", "File.Copy", "Directory.Create", "StreamWriter", "FileMode.Create", "Save", "File.Delete"}

CAMEL = re.compile(r"(?<=[a-z0-9])(?=[A-Z])|(?<=[A-Z])(?=[A-Z][a-z])")
NOT_WORD = re.compile(r"[^A-Za-z0-9]+")


def words(*texts: str | None) -> set[str]:
    out = set()
    for text in texts:
        for part in NOT_WORD.split(text or ""):
            if part:
                out.add(part.lower())
                out.update(w.lower() for w in CAMEL.split(part) if w)
    return out


def extension(path: str) -> str:
    name = (PureWindowsPath(path) if "\\" in path else PurePosixPath(path.split("?")[0])).name
    return ("." + name.rsplit(".", 1)[1].lower()) if "." in name.strip(".") else ""


@dataclass(frozen=True)
class Use:
    """One place the code uses the path: the file calls there and the class it sits in."""
    calls: tuple[str, ...]
    in_class: str | None


@dataclass(frozen=True)
class Classification:
    category: str
    method: str            # rule, or review when no rule holds
    actual_usage: str
    reason: str


def describe_uses(uses: list[Use]) -> str:
    """Every usage, in words: "file read, existence check in FileContentMiddleware; file write in Exporter"."""
    by_class: dict[str, list[str]] = {}
    for use in uses:
        for call in use.calls:
            phrases = by_class.setdefault(use.in_class or "the code", [])
            if CALL_WORDS.get(call, call) not in phrases:
                phrases.append(CALL_WORDS.get(call, call))
    return "; ".join(f"{', '.join(p)} in {c}" for c, p in by_class.items())


def classify(*, path_type: str, value: str, key: str | None, code_name: str | None, uses: list[Use]) -> Classification:
    named = words(key, code_name)
    in_path = words(value)
    ext = extension(value) if path_type not in ("CONTENT_ROOT", "WEB_ROOT", "BASE_DIRECTORY", "SPECIAL_FOLDER",
                                                "TEMP_DIRECTORY") else ""
    calls = {c for u in uses for c in u.calls}
    classes = {u.in_class for u in uses if u.in_class}
    used = describe_uses(uses)
    where = f"key {key}" if key else f"name {code_name}" if code_name else None

    def usage(purpose: str) -> str:
        return f"{purpose} ({used})" if used else purpose

    def rule(category: str, purpose: str, reason: str) -> Classification:
        return Classification(category, "rule", usage(purpose), reason)

    # 1. What the path type itself proves.
    if path_type == "NAMED_PIPE":
        return Classification(REVIEW, "rule", "Named pipe: inter-process communication, not file storage",
                              "A named pipe is no file path category: review how the processes communicate.")
    if path_type in ("PHYSICAL_DEVICE", "RESERVED_DEVICE"):
        return Classification(REVIEW, "rule", f"Windows device ({value}), not a file",
                              "A device path is no file path category: review the hardware or device dependency.")
    if path_type in ("CONTENT_ROOT", "BASE_DIRECTORY", "WEB_ROOT"):
        api = {"CONTENT_ROOT": "ContentRootPath", "BASE_DIRECTORY": "AppContext.BaseDirectory",
               "WEB_ROOT": "WebRootPath"}[path_type]
        return rule("APP_RUNTIME", f"Application folder resolved at run time ({api})",
                    f"Built from {api}, the application's own run-time folder.")
    if path_type == "TEMP_DIRECTORY":
        return rule("TEMPORARY", "Temporary file location (Path.GetTempPath)", "Built from the system temp folder.")
    if path_type == "SPECIAL_FOLDER":
        found = re.search(r"SpecialFolder\.(\w+)", value)
        folder = found.group(1) if found else ""
        if folder.lower() in USER_FOLDERS:
            return rule(REVIEW, f"User folder resolved at run time (SpecialFolder.{folder})",
                        f"SpecialFolder.{folder} is the running user's own folder.")
        if folder.lower() in ("commonapplicationdata", "commondocuments"):
            return rule("FILE_WRITE", f"Machine-wide data folder resolved at run time (SpecialFolder.{folder})",
                        f"SpecialFolder.{folder} is shared application data storage.")
        if folder.lower() in ("programfiles", "programfilesx86", "system", "systemx86", "windows"):
            return rule("APP_RUNTIME", f"System or program folder resolved at run time (SpecialFolder.{folder})",
                        f"SpecialFolder.{folder} holds programs and runtime files.")
    if path_type == "ENVIRONMENT_VARIABLE":
        variable = re.match(r"^%([^%]+)%", value).group(1).upper()
        if variable in ("TEMP", "TMP"):
            return rule("TEMPORARY", f"Temporary file location (%{variable}%)", f"Starts with %{variable}%.")
        if variable in USER_VARIABLES:
            return rule(REVIEW, f"User folder (%{variable}%)", f"Starts with %{variable}%, the user's folder.")
        if variable in ("PROGRAMDATA", "ALLUSERSPROFILE", "PUBLIC"):
            return rule("FILE_WRITE", f"Machine-wide data folder (%{variable}%)", f"Starts with %{variable}%.")
        return rule("APP_RUNTIME", f"System folder (%{variable}%)", f"Starts with %{variable}%.")
    if key and key.lower() in ("aspnetcore@processpath", "aspnetcore@arguments"):
        return rule("EXECUTABLE", "IIS starts the application from this path (web.config)",
                    f"{key} is the program IIS runs.")

    # 2. What the code loads it as. Several purposes: list them all, decide none.
    loaded = []
    if "X509 load" in calls:
        loaded.append(("CERTIFICATE", "X509 certificate loading"))
    if "Process.Start" in calls:
        loaded.append(("EXECUTABLE", "Process execution"))
    if calls & {"Assembly.Load", "NativeLibrary.Load", "DllImport"}:
        loaded.append(("LIBRARY", "Library loading"))
    if LOG_WORDS & words(*classes) and calls & WRITES:
        loaded.append(("LOGGING", "Log writing"))
    if len({c for c, _ in loaded}) > 1:
        return Classification(REVIEW, "rule", usage("Several purposes: " + ", ".join(p for _, p in loaded)),
                              "Used for more than one purpose: every usage is listed; review which applies.")
    if loaded:
        category, purpose = loaded[0]
        return rule(category, purpose, f"The code uses it for {purpose.lower()}.")

    # 3. User-specific folders written into the path.
    if re.match(r"^[A-Za-z]:\\(?:Users|Documents and Settings)\\(?!Public\\|Default\\)", value, re.I):
        if not (ext in CERT_EXT or SECRET_WORDS & (named | in_path)):
            return rule(REVIEW, "User profile folder", "The path is under a user's profile folder.")

    # 4. Certificates, then secret stores (a secret directory is not a certificate).
    secret = sorted(SECRET_WORDS & (named | in_path))
    cert_named = sorted(CERT_WORDS & set(secret))
    if ext in CERT_EXT or cert_named:
        return rule("CERTIFICATE", "Certificate or key", f"A certificate or key location ({ext or ', '.join(cert_named)}).")
    if secret:
        return rule("SECRET_LOCATION", "Secret storage", f"A secret location ({', '.join(secret)}).")

    # 5. Logging: the key or name says log, a .log file, or the IIS stdout log.
    log_named = sorted(LOG_WORDS & named)
    if (key or "").lower() == "aspnetcore@stdoutlogfile":
        return rule("LOGGING", "IIS stdout log (web.config)", "aspNetCore stdoutLogFile is the IIS stdout log.")
    if log_named or ext == ".log":
        why = f"{where} says {', '.join(log_named)}" if log_named else "a .log file"
        return rule("LOGGING", "Log file location", f"A log location: {why}.")

    # 6. Temporary: the key or name says so, or a Temp folder the code writes to.
    if TEMP_WORDS & named or (TEMP_WORDS & in_path and calls & WRITES):
        return rule("TEMPORARY", "Temporary file location", "Named as a temporary location.")

    # 7. Network shares: the path's syntax proves it.
    if path_type in NETWORK_TYPES:
        return rule("FILE_EXCHANGE", "Network share access" if used else "Network share or remote storage",
                    "A network share or remote store, by its path syntax.")

    # 8. By file type and use.
    if ext in LIBRARY_EXT:
        return rule("LIBRARY", "Library file", f"A {ext} library file.")
    if ext == ".exe":
        return rule("EXECUTABLE", "Executable file", "An .exe file.")
    reads_only = bool(calls) and not (calls & WRITES)
    if ext in CONFIG_EXT and not (calls & WRITES):
        return rule("CONFIGURATION", "Configuration file loading" if reads_only else "Configuration file",
                    f"A {ext} settings file{' the code reads' if reads_only else ''}.")
    if ext in CONTENT_EXT and reads_only:
        return rule("FILE_READ", f"{ext[1:].upper()} content loading", f"A {ext} file the code only reads.")
    if calls & WRITES or "Directory.List" in calls:
        return rule("FILE_WRITE", "File storage", "The code writes, copies or lists files there.")

    hints = sorted(in_path & {"archive", "backup", "export", "import", "upload", "content", "template", "data",
                              "documents", "reports", "logs"})
    hint = f" The path's words ({', '.join(hints)}) are only a hint." if hints else ""
    return Classification(REVIEW, "review", usage("No use found in the code" if not used else "Use not recognised"),
                          f"Not enough evidence to determine the purpose.{hint}")
