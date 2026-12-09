"""Hardcoded path detection (docs/38-PATH-CLASSIFICATION.md Part C): every path a repository's C# code and
configuration files hold, with its path type (path_categories.json), by Regex rules alone. Static: no path is ever
opened, and no share, server or URL is contacted.

Where paths are looked for:

- C# files: string literals (regular, verbatim, interpolated), never comments; and the .NET APIs that produce a path
  at run time (ContentRootPath, WebRootPath, AppContext.BaseDirectory, Environment.GetFolderPath, Server.MapPath).
- JSON configuration (appsettings*.json, launchSettings.json): every string value, with its key (`A:B:C`).
- XML configuration (*.config, *.SetParameters.xml): attribute values and element text, keyed by the `key` or `name`
  of their element (`<add key="X" value="..."/>`, `<environmentVariable name="X" value="..."/>`), else
  `element@attribute` (`aspNetCore@stdoutLogFile`).

Path types are decided by `path_type_of`, specific patterns before broad ones (Part C, rule precedence): URI schemes
first; then the `\\\\.\\` and `\\\\?\\` namespaces (pipe, device, volume GUID, extended-length) before any UNC rule;
WebDAV and administrative shares before plain UNC; drive-rooted `C:\\` apart from drive-relative `C:folder`; `~/`;
relative paths last. A reserved device name (NUL, CON, COM1...) counts only as the argument of a file call. A plain
HTTP/HTTPS address is a path only when it names a file or cloud storage: an API endpoint is not a path (the outbound
inventory lists those).

Secrets: a value under a key or C# name that marks it secret, or shaped like a connection string or a credential, is
never read. URIs are shown without their user name, password or query string.

Bounds: at most MAX_FILES files and MAX_FILE_BYTES per file are read.
"""
import json
import os
import re
from dataclasses import dataclass
from pathlib import Path

MAX_FILES = 20000
MAX_FILE_BYTES = 2 * 1024 * 1024
MAX_VALUE = 1024
SKIPPED_DIRS = {".git", ".vs", ".vscode", ".idea", "bin", "obj", "node_modules", "packages", "TestResults", ".github"}
JSON_FILES = re.compile(r"^(?:appsettings(?:\.[\w-]+)*|launchSettings)\.json$", re.I)
XML_FILES = re.compile(r"(?:\.config|\.SetParameters\.xml|^parameters\.xml)$", re.I)
# Build tooling, not the application: package feeds and package lists.
NOT_APPLICATION = re.compile(r"^(?:nuget\.config|packages\.config)$", re.I)

SENSITIVE = re.compile(r"(?i)(?:password|passwd|pwd|secret(?!s?[_\-:.]?(?:dir|directory|folder|path|root|location|store|share))|token|api[_-]?key|"
                       r"client[_-]?secret|connection[_-]?string|sas|account[_-]?key|private[_-]?key)")
CONNECTION_STRING = re.compile(r"(?i)(?:^|;)\s*(?:server|data source|initial catalog|user id|uid|password|pwd|"
                               r"accountkey|sharedaccesssignature|endpoint)\s*=")
CREDENTIAL = re.compile(r"\b(?:ghp|gho|ghu|ghs|ghr)_[A-Za-z0-9]{20,}|\bAKIA[0-9A-Z]{16}\b|\beyJ[A-Za-z0-9_-]{10,}\.")

FILE_EXT = r"\.[A-Za-z][A-Za-z0-9]{0,5}"
WEB_FILE = re.compile(r"/[^/?#]+\.(?:pdf|docx?|xlsx?|csv|txt|zip|gz|xml|json|png|jpe?g|gif|svg|html?|rtf|dat|bak|tar|7z)(?:[?#]|$)", re.I)
CLOUD_HOST = re.compile(r"(?i)^[a-z0-9-]+\.(?:blob|file|dfs|queue|table)\.core\.windows\.net$|"
                        r"(?:^|\.)s3[.-](?:[a-z0-9-]+\.)?amazonaws\.com$|\.s3\.amazonaws\.com$|^s3\.amazonaws\.com$")
RESERVED = re.compile(r"^(?:NUL|CON|PRN|AUX|COM[1-9]|LPT[1-9])(?:\.[A-Za-z0-9]{1,4})?$", re.I)
FILE_CALL = re.compile(r"\b(?:File\.\w+|Directory\.\w+|FileStream|StreamWriter|StreamReader|FileInfo|CreateFile\w*|"
                       r"Open\w*)\s*\(")

RUNTIME = (
    ("CONTENT_ROOT", re.compile(r"\bContentRootPath\b")),
    ("WEB_ROOT", re.compile(r"\bWebRootPath\b")),
    ("BASE_DIRECTORY", re.compile(r"\bAppContext\.BaseDirectory\b|\bAppDomain\.CurrentDomain\.BaseDirectory\b")),
    ("SPECIAL_FOLDER", re.compile(r"\bEnvironment\.GetFolderPath\s*\(\s*(?:System\.)?(?:Environment\.)?SpecialFolder\.\w+")),
    ("MAP_PATH", re.compile(r"\b(?:Server|HostingEnvironment)\.MapPath\s*\(")),
    ("TEMP_DIRECTORY", re.compile(r"\bPath\.GetTemp(?:Path|FileName)\s*\(")),
)
ENVIRONMENT_VARIABLES = ("TEMP", "TMP", "USERPROFILE", "APPDATA", "LOCALAPPDATA", "PROGRAMDATA", "ALLUSERSPROFILE",
                         "PROGRAMFILES", "PROGRAMFILES(X86)", "SYSTEMROOT", "WINDIR", "HOMEDRIVE", "HOMEPATH", "PUBLIC")


def path_type_of(value: str) -> str | None:
    """The path type of one string value, or None when it is not a path. Order matters: see the module docstring."""
    v = value.strip()
    if not v or len(v) > MAX_VALUE or "\n" in v or "\r" in v:
        return None
    lower = v.lower()

    # URIs, before any Windows path rule.
    if lower.startswith("file:"):
        if re.match(r"^file:///?[a-z]:[/\\]", lower) or re.match(r"^file:///[^/]", lower):
            return "FILE_URI"
        if re.match(r"^file://(?!localhost/)[a-z0-9][a-z0-9._-]*/", lower):
            return "UNC_FILE_URI"
        return "FILE_URI" if re.match(r"^file://localhost/", lower) else None
    if re.match(r"^ftps?://[a-z0-9]", lower):
        return "FTP_URI"
    if re.match(r"^sftp://[a-z0-9]", lower):
        return "SFTP_URI"
    if re.match(r"^s3://[a-z0-9]", lower):
        return "CLOUD_STORAGE_URI"
    if re.match(r"^https?://", lower):
        host = re.match(r"^https?://(?:[^@/]*@)?([^/:?#]+)", lower)
        if host and CLOUD_HOST.search(host.group(1)):
            return "CLOUD_STORAGE_URI"
        return "HTTP_URI" if WEB_FILE.search(v) else None
    if re.match(r"^[a-z][a-z0-9+.-]*://", lower):
        return None                                            # another scheme, or a malformed one: not a path

    # A regular expression (Web Deploy parameter scopes: \\App\.exe\.config$) is not a path.
    if re.search(r"\\\.[A-Za-z]", v) and (v.endswith("$") or v.startswith("^")):
        return None
    # An MSMQ queue name (.\private$\queue, server\private$\queue) is a queue, not a file path.
    if re.search(r"\\(?:private|public|system)\$(?:\\|$)", v, re.I) or lower.startswith(("formatname:", "direct=")):
        return None

    # The \\.\ and \\?\ namespaces, before UNC.
    if re.match(r"^\\\\\.\\pipe\\.+", v, re.I):
        return "NAMED_PIPE"
    if re.match(r"^\\\\\.\\[A-Za-z]", v):
        return "PHYSICAL_DEVICE"
    if re.match(r"^\\\\\?\\Volume\{[0-9A-Fa-f-]{36}\}\\", v):
        return "VOLUME_GUID"
    if re.match(r"^\\\\\?\\", v):
        return "EXTENDED_LENGTH"

    # Network shares: WebDAV and administrative shares before plain UNC.
    if re.match(r"^\\\\[A-Za-z0-9][^\\\s]*\\DavWWWRoot(?:\\|$)", v, re.I) or re.match(r"^\\\\[A-Za-z0-9][^\\\s]*@SSL(?:@\d+)?\\", v, re.I):
        return "WEBDAV"
    if re.match(r"^\\\\[A-Za-z0-9][A-Za-z0-9._-]*\\(?:[A-Za-z]\$|ADMIN\$)(?:\\|$)", v, re.I):
        return "ADMIN_SHARE"
    if re.match(r"^\\\\[A-Za-z0-9][A-Za-z0-9._$-]*\\[A-Za-z0-9._$ -]+(?:\\|$)", v):
        return "UNC"

    # Drives: rooted apart from drive-relative.
    if re.match(r"^[A-Za-z]:[\\/](?:[^\\/:*?\"<>|\r\n]+[\\/]?)*$", v):
        return "WINDOWS_ABSOLUTE"
    if (re.match(r"^[A-Za-z]:(?![\\/])[\w.$ -]+(?:\\[\w.$ -]+)*$", v) and v.count(":") == 1
            and ("\\" in v or re.search(rf"{FILE_EXT}$", v))):
        return "DRIVE_RELATIVE"

    # %TEMP%\..., %USERPROFILE%\...: a known Windows variable, then a separator (a "%s%" format string is not one).
    env = re.match(r"^%([A-Za-z_()0-9]+)%[\\/]", v)
    if env and env.group(1).upper() in ENVIRONMENT_VARIABLES:
        return "ENVIRONMENT_VARIABLE"

    if v.startswith("~/") and len(v) > 2:
        return "APP_RELATIVE"

    # Relative, last: a ./ or ../ start, or backslash-separated names ending in a file name. A DOMAIN\user name has
    # no file name, and a URL route uses forward slashes, so neither counts.
    if re.match(r"^\.\.?[\\/][\w.$ -]+(?:[\\/][\w.$ -]+)*[\\/]?$", v):
        return "RELATIVE"
    if re.match(rf"^[\w.$-]+(?:\\[\w.$ -]+)*\\[\w.$ -]+{FILE_EXT}$", v):
        return "RELATIVE"
    return None


def display_value(value: str) -> str:
    """What may be shown: a URI without user name, password or query string."""
    v = value.strip()
    v = re.sub(r"^([a-z][a-z0-9+.-]*://)[^/@\s]*@", r"\1***@", v, flags=re.I)
    return re.sub(r"\?.*$", "?…", v) if "://" in v else v


def is_secret(key: str | None, value: str) -> bool:
    return bool((key and SENSITIVE.search(key)) or CONNECTION_STRING.search(value) or CREDENTIAL.search(value))


@dataclass
class Found:
    file: str
    line: int | None
    value: str                   # as shown: credentials and query strings removed
    path_type: str
    resolution: str              # "literal", or the .NET API that produces it (ContentRootPath, Server.MapPath, ...)
    key: str | None              # configuration key, environment variable or element@attribute
    code_name: str | None        # the C# name the literal is assigned to
    declaring_type: str | None   # the C# type it sits in
    detected_by: str = "pattern" # "scanner": the existing fingerprint scanner; "pattern": these additional patterns


# ---------------------------------------------------------------- files

def repository_files(root: Path):
    count = 0
    for directory, dirs, names in os.walk(root):
        dirs[:] = sorted(d for d in dirs if d not in SKIPPED_DIRS)
        for name in sorted(names):
            if not (name.endswith(".cs") or JSON_FILES.search(name) or XML_FILES.search(name)) or NOT_APPLICATION.search(name):
                continue
            path = Path(directory) / name
            try:
                if path.stat().st_size > MAX_FILE_BYTES:
                    continue
            except OSError:
                continue
            count += 1
            if count > MAX_FILES:
                return
            yield path


def detect(root: Path) -> list[Found]:
    root = Path(root)
    found: list[Found] = []
    for path in repository_files(root):
        relative = path.relative_to(root).as_posix()
        try:
            text = path.read_text(encoding="utf-8-sig", errors="replace")
        except OSError:
            continue
        if path.suffix.lower() == ".cs":
            found += from_csharp(text, relative)
        elif path.suffix.lower() == ".json":
            found += from_json(text, relative)
        else:
            found += from_xml(text, relative)
    seen, unique = set(), []
    for f in found:
        key = (f.file, f.line, f.value, f.path_type)
        if key not in seen:
            seen.add(key)
            unique.append(f)
    return sorted(unique, key=lambda f: (f.file, f.line or 0, f.value))


# ---------------------------------------------------------------- C#

CLASS = re.compile(r"\b(?:class|record|struct|interface)\s+([A-Za-z_]\w*)")
ASSIGNED = re.compile(r"\b([A-Za-z_]\w*)\s*(?:=>|=)\s*$")


def csharp_literals(text: str):
    """(start offset, value) of every string literal, and the code with literals and comments blanked (same offsets),
    so API searches never match inside a string or a comment."""
    out, code, i, n = [], list(text), 0, len(text)

    def blank(a, b):
        for k in range(a, b):
            if code[k] not in "\r\n":
                code[k] = " "

    while i < n:
        c = text[i]
        if text.startswith("//", i):
            j = text.find("\n", i)
            j = n if j < 0 else j
            blank(i, j)
            i = j
        elif text.startswith("/*", i):
            j = text.find("*/", i + 2)
            j = n if j < 0 else j + 2
            blank(i, j)
            i = j
        elif text.startswith('"""', i):                       # raw string literal: skipped whole
            j = text.find('"""', i + 3)
            j = n if j < 0 else j + 3
            blank(i, j)
            i = j
        elif c == "'":
            m = re.match(r"'(?:[^'\\\n]|\\.){1,8}'", text[i:])
            j = i + (len(m.group(0)) if m else 1)
            blank(i, j)
            i = j
        elif c in "@$" and re.match(r"(?:@\$|\$@|@)\"", text[i:]):
            start = text.index('"', i)
            j, buf = start + 1, []
            while j < n:
                if text[j] == '"':
                    if j + 1 < n and text[j + 1] == '"':
                        buf.append('"')
                        j += 2
                        continue
                    break
                buf.append(text[j])
                j += 1
            out.append((i, "".join(buf)))
            blank(i, min(j + 1, n))
            i = j + 1
        elif c == '"' or (c == "$" and text.startswith('$"', i)):
            start = text.index('"', i)
            j, buf = start + 1, []
            while j < n and text[j] not in '"\n':
                if text[j] == "\\" and j + 1 < n:
                    nxt = text[j + 1]
                    buf.append({"n": "\n", "t": "\t", "r": "\r", "0": "\0"}.get(nxt, nxt))
                    j += 2
                    continue
                buf.append(text[j])
                j += 1
            out.append((i, "".join(buf)))
            blank(i, min(j + 1, n))
            i = j + 1
        else:
            i += 1
    return out, "".join(code)


def _line_of(text: str, offset: int) -> int:
    return text.count("\n", 0, offset) + 1


def _type_at(lines: list[str], index: int) -> str | None:
    for k in range(index, -1, -1):
        m = CLASS.search(lines[k])
        if m:
            return m.group(1)
    return None


def from_csharp(text: str, file: str) -> list[Found]:
    literals, code = csharp_literals(text)
    code_lines = code.split("\n")
    source_lines = text.split("\n")
    out, literal_lines = [], set()
    for offset, value in literals:
        line = _line_of(text, offset)
        before = code[text.rfind("\n", 0, offset) + 1:offset]
        named = ASSIGNED.search(before)
        name = named.group(1) if named else None
        if is_secret(name, value) or (re.search(r"(?i)\b\w*(?:password|secret|token|apikey)\w*\s*[:=]", before)):
            continue
        kind = path_type_of(value)
        if kind is None and RESERVED.match(value.strip()) and FILE_CALL.search(code_lines[line - 1]):
            kind = "RESERVED_DEVICE"
        if kind is None:
            continue
        api = next((label for label, pattern in RUNTIME if pattern.search(code_lines[line - 1])), None)
        out.append(Found(file, line, display_value(value), kind, api or "literal", None, name,
                         _type_at(code_lines, line - 1)))
        literal_lines.add(line)
    for index, line_text in enumerate(code_lines):
        for kind, pattern in RUNTIME:
            m = pattern.search(line_text)
            if not m or (index + 1) in literal_lines:
                continue
            if re.search(r"\b(?:interface|abstract)\b|\{\s*get;", line_text):
                continue                                       # a declaration of the API, not a use of it
            expression = source_lines[index].strip()[:200]
            named = re.search(r"\b([A-Za-z_]\w*)\s*=(?!=)", line_text[:m.start()])
            out.append(Found(file, index + 1, expression, kind, kind, None, named.group(1) if named else None,
                             _type_at(code_lines, index)))
            break
    return out


# ---------------------------------------------------------------- JSON

def _strip_json_comments(text: str) -> str:
    return "\n".join(line for line in text.split("\n") if not line.lstrip().startswith("//"))


def from_json(text: str, file: str) -> list[Found]:
    try:
        data = json.loads(text)
    except json.JSONDecodeError:
        try:
            data = json.loads(_strip_json_comments(text))
        except json.JSONDecodeError:
            return []
    lines = text.split("\n")
    out, cursor = [], {}

    def line_of(key_leaf: str, value: str) -> int | None:
        encoded = json.dumps(value, ensure_ascii=False)[1:-1]
        start = cursor.get(encoded, 0)
        for k in range(start, len(lines)):
            if encoded in lines[k] and (f'"{key_leaf}"' in lines[k] or key_leaf.isdigit()):
                cursor[encoded] = k + 1
                return k + 1
        for k in range(len(lines)):
            if encoded in lines[k]:
                return k + 1
        return None

    def walk(node, keys):
        if isinstance(node, dict):
            for k, v in node.items():
                walk(v, keys + [str(k)])
        elif isinstance(node, list):
            for i, v in enumerate(node):
                walk(v, keys + [str(i)])
        elif isinstance(node, str):
            key = ":".join(keys) or None
            if is_secret(key, node):
                return
            kind = path_type_of(node)
            if kind:
                out.append(Found(file, line_of(keys[-1] if keys else "", node), display_value(node), kind, "literal",
                                 key, None, None))

    walk(data, [])
    return out


# ---------------------------------------------------------------- XML configuration

ATTRIBUTE = re.compile(r"([A-Za-z_][\w:.-]*)\s*=\s*\"([^\"]*)\"")
TAG = re.compile(r"<([A-Za-z_][\w:.-]*)([^<>]*)>")
TEXT = re.compile(r">([^<>]+)<")


def from_xml(text: str, file: str) -> list[Found]:
    """Each element on its own, even across lines (`<aspNetCore ...` over several): its values are keyed by its own
    `key` or `name`, so one secret setting never hides the next."""
    out = []
    for tag in TAG.finditer(text):
        element, body = tag.group(1), tag.group(2)
        attributes = list(ATTRIBUTE.finditer(body))
        named = {m.group(1).lower(): m.group(2) for m in attributes}
        label = named.get("key") or named.get("name")
        for m in attributes:
            attribute, low = m.group(1), m.group(1).lower()
            if low.startswith("xmlns") or low in ("key", "name", "type", "connectionstring"):
                continue
            if label:
                key = label if low == "value" else f"{label}@{attribute}"
            else:
                key = element if low == "value" else f"{element}@{attribute}"
            value = _xml_unescape(m.group(2))
            if is_secret(key, value):
                continue
            kind = path_type_of(value)
            if kind:
                out.append(Found(file, _line_of(text, tag.start(2) + m.start(2)), display_value(value), kind, "literal",
                                 key, None, None))
    for m in TEXT.finditer(text):
        value = _xml_unescape(m.group(1).strip())
        opener = None
        for tag in TAG.finditer(text, max(0, m.start() - 400), m.start() + 1):
            opener = tag.group(1)
        if value and not is_secret(opener, value):
            kind = path_type_of(value)
            if kind:
                out.append(Found(file, _line_of(text, m.start(1)), display_value(value), kind, "literal", opener, None,
                                 None))
    return out


def _xml_unescape(value: str) -> str:
    return (value.replace("&quot;", '"').replace("&apos;", "'").replace("&lt;", "<").replace("&gt;", ">")
            .replace("&amp;", "&"))
