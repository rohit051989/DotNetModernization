"""How a hardcoded Windows path is used (docs/38-PATH-CLASSIFICATION.md Part C): plain text search of the
repository's C# files, no compiler and no LLM.

A path is found in one of three places, and each is followed to the code that uses it:

- a configuration value (appsettings*.json, web.config): its key. `Archive:SharePath` is read either by its full
  key (`Configuration["Archive:SharePath"]`), or through an options class bound to its section
  (`SectionName = "Archive"`) and then by the property named like the key's last part (`_settings.SharePath`) in
  the files that name that class;
- an environment variable set in web.config: `GetEnvironmentVariable("NAME")` or the name as a key;
- a C# string literal: the name it is assigned to (`const string ArchiveShare = @"\\\\server\\share"`), then that
  name wherever it is used. A path built at run time and assigned to a name (`var path = Path.GetTempFileName();`,
  `_work = Path.Combine(...)`) is followed the same way: a local within its own block, a field in its file. A literal
  passed straight to a call is its own use.

A value the C# code never names may still be used, by the host or by a library (reviewer, 27 Nov: a path no code uses
is not shown, so such a use must be found):

- web.config's `aspNetCore` element (`aspNetCore@processPath`, `aspNetCore@stdoutLogFile`): used by IIS, through the
  ASP.NET Core Module;
- an environment variable (web.config, launchSettings.json) read by a library: a call named after the variable
  (`ENTERPRISE_VAULT_SECRETS_DIR` and `.AddEnterpriseVaultSecrets()`).

Each use line, and a local variable it assigns followed one hop within the next lines, is checked for the file
system calls that say what the code does with the path: reads it, writes it, deletes it, loads it as a certificate
(X509Certificate2) or a library (Assembly.LoadFrom, NativeLibrary.Load, DllImport), or starts it (Process.Start). The class and
the method each use sits in are kept too (the element using the path): a `FileLoggerProvider` writing to a folder is
a log folder.

Bounded: at most MAX_FILES C# files are read, and at most MAX_USES uses are kept per path.
"""
import os
import re
from dataclasses import dataclass, field
from pathlib import Path, PurePath

MAX_FILES = 20000
MAX_USES = 12
MAX_LINE = 200
SNIPPET_RADIUS = 2
FOLLOW_LINES = 15
SKIPPED_DIRS = {".git", ".vs", "bin", "obj", "node_modules", "packages", "TestResults"}

# (access, call label, pattern). The label is what the evidence names; the access is what it means.
CALLS = (
    ("read", "File.Read", re.compile(r"\bFile\.(?:ReadAll\w*|ReadLines\w*|OpenRead|OpenText)\s*\(")),
    ("read", "File.Exists", re.compile(r"\b(?:File|Directory)\.Exists\s*\(")),
    ("read", "Directory.List", re.compile(r"\bDirectory\.(?:GetFiles|EnumerateFiles|GetDirectories|EnumerateDirectories)\s*\(")),
    ("read", "StreamReader", re.compile(r"\bnew\s+StreamReader\s*\(")),
    ("read", "PhysicalFile", re.compile(r"\bPhysicalFile(?:Provider|Result)?\s*\(")),
    ("read", "Load", re.compile(r"\b(?:XDocument|XElement|Image|Bitmap)\.(?:Load|FromFile)\s*\(")),
    ("read", "FileMode.Open", re.compile(r"\bFileMode\.Open\b")),
    ("write", "File.Write", re.compile(r"\bFile\.(?:WriteAll\w*|AppendAll\w*|AppendText|CreateText|Create|OpenWrite)\s*\(")),
    ("write", "File.Copy", re.compile(r"\bFile\.(?:Copy|Move|Replace)\s*\(")),
    ("write", "Directory.Create", re.compile(r"\bDirectory\.(?:CreateDirectory|Move)\s*\(")),
    ("write", "StreamWriter", re.compile(r"\bnew\s+StreamWriter\s*\(")),
    ("write", "FileMode.Create", re.compile(r"\bFileMode\.(?:Create\w*|Append|OpenOrCreate)\b")),
    ("write", "Save", re.compile(r"\.Save(?:As)?\s*\(")),
    ("delete", "File.Delete", re.compile(r"\b(?:File|Directory)\.Delete\s*\(")),
    # What a path is loaded as: a certificate, a program to run, a library.
    ("read", "X509 load", re.compile(r"\bnew\s+X509Certificate2?\s*\(|\bX509Certificate2?\.CreateFrom\w*\s*\(|"
                                     r"\bX509Certificate2?\.Load\w*\s*\(")),
    ("read", "Process.Start", re.compile(r"\bProcess\.Start\s*\(|\bnew\s+ProcessStartInfo\s*\(")),
    ("read", "Assembly.Load", re.compile(r"\bAssembly\.(?:LoadFrom|LoadFile|UnsafeLoadFrom)\s*\(|\bLoadFromAssemblyPath\s*\(")),
    ("read", "NativeLibrary.Load", re.compile(r"\bNativeLibrary\.(?:Load|TryLoad)\s*\(|\bLoadLibrary\w*\s*\(")),
    ("read", "DllImport", re.compile(r"\bDllImport\s*\(")),
)
CLASS = re.compile(r"\b(?:class|record|struct)\s+([A-Za-z_]\w*)")
ASSIGNED_NAME = re.compile(
    r"\b([A-Za-z_]\w*)\s*(?:=>|=)\s*(?:@\$|\$@|@|\$)?\"")
# A method, constructor, local function or accessor's declaration: optional modifiers and a return type, a name, then
# `(`; never a call (no `;` before the parameters end) and never a control statement.
METHOD = re.compile(r"^\s*(?:\[[^\]]*\]\s*)*(?:(?:public|private|protected|internal|static|async|override|virtual|sealed|"
                    r"abstract|extern|unsafe|new|partial|readonly)\s+)*(?:[\w<>\[\],.?]+\s+)?([A-Za-z_]\w*)\s*(?:<[^>()]*>)?\s*\(")
NOT_METHODS = {"if", "for", "foreach", "while", "switch", "catch", "using", "lock", "return", "new", "nameof", "typeof",
               "else", "when", "fixed", "throw", "await", "base", "this", "sizeof", "default", "checked", "unchecked"}
LOCAL_ASSIGNMENT = re.compile(r"\b(?:var|string|[A-Z]\w*)\s+([a-z_]\w*)\s*=")
# A declaration or assignment that holds a path built at run time: `var path = Path.GetTempFileName();`,
# `private readonly string _work = Path.Combine(...)`. Never a comparison or a lambda.
DECLARED_NAME = re.compile(r"^\s*(?:[\w<>\[\],.?]+\s+)*([A-Za-z_]\w*)\s*=(?![=>])")
IIS = "IIS (ASP.NET Core Module)"
ENVIRONMENT_NAME = re.compile(r"[A-Z][A-Z0-9]*(?:_[A-Z0-9]+)+")


@dataclass
class Use:
    file: str
    line: int
    calls: list[str]
    access: list[str]
    in_class: str | None
    snippet: list[str] = field(default_factory=list)
    in_method: str | None = None
    used_by: str | None = None    # the host or library using it, where the C# code does not name it

    def as_dict(self, with_code: bool) -> dict:
        out = {"file": self.file, "line": self.line, "calls": self.calls, "inClass": self.in_class,
               "inMethod": self.in_method}
        if self.used_by:
            out["usedBy"] = self.used_by
        if with_code:
            out["snippet"] = self.snippet
        return out


@dataclass
class Usage:
    found_by: str | None          # config-key, options-class, environment-variable, code-name, literal, or None
    code_name: str | None         # the C# name holding the literal, or the options class
    uses: list[Use]

    @property
    def access(self) -> str:
        kinds = {a for u in self.uses for a in u.access}
        reads, writes = "read" in kinds, bool(kinds & {"write", "delete"})
        return "read-write" if reads and writes else "read" if reads else "write" if writes else "unknown"

    @property
    def classes(self) -> list[str]:
        return sorted({u.in_class for u in self.uses if u.in_class})


class SourceIndex:
    """The repository's C# files, read once per run."""

    def __init__(self, root: Path):
        self.root = Path(root)
        self._files: dict[str, list[str]] | None = None

    @property
    def files(self) -> dict[str, list[str]]:
        if self._files is None:
            self._files = {}
            for directory, dirs, names in os.walk(self.root):
                dirs[:] = sorted(d for d in dirs if d not in SKIPPED_DIRS and not d.startswith("."))
                for name in sorted(names):
                    if not name.endswith(".cs") or len(self._files) >= MAX_FILES:
                        continue
                    path = Path(directory) / name
                    try:
                        text = path.read_text(encoding="utf-8-sig", errors="replace")
                    except OSError:
                        continue
                    self._files[path.relative_to(self.root).as_posix()] = text.splitlines()
        return self._files

    def containing(self, needle: str) -> list[str]:
        return [f for f, lines in self.files.items() if any(needle in line for line in lines)]


def _calls(text: str) -> tuple[list[str], list[str]]:
    hits = [(access, label) for access, label, pattern in CALLS if pattern.search(text)]
    return sorted({label for _, label in hits}), sorted({access for access, _ in hits})


def _class_at(lines: list[str], index: int) -> str | None:
    for i in range(index, -1, -1):
        found = CLASS.search(lines[i])
        if found:
            return found.group(1)
    return None


def _method_at(lines: list[str], index: int) -> str | None:
    """The method (constructor, local function) whose body holds line `index`: walking up, the first declaration
    reached while inside an open block; None at class level (a field or property initializer) or in top-level
    statements."""
    balance = 0
    for i in range(index - 1, -1, -1):
        line = lines[i].split("//", 1)[0]
        balance += line.count("}") - line.count("{")
        if CLASS.search(line) and balance < 0:
            return None
        if balance < 0 or line.rstrip().endswith(")") or "=>" in line:
            found = METHOD.match(line)
            if found and found.group(1) not in NOT_METHODS and not line.rstrip().endswith(";"):
                if balance < 0 or "=>" in line:
                    return found.group(1)
    return None


def _snippet(lines: list[str], index: int) -> list[str]:
    start, end = max(0, index - SNIPPET_RADIUS), min(len(lines), index + SNIPPET_RADIUS + 1)
    return [lines[i].strip()[:MAX_LINE] for i in range(start, end)]


def _use(index: SourceIndex, file: str, line_index: int) -> Use:
    lines = index.files[file]
    text = lines[line_index]
    # One hop: `var target = Path.Combine(ArchiveShare, name);` then `File.Copy(source, target)` a few lines on.
    assigned = LOCAL_ASSIGNMENT.search(text)
    if assigned:
        local = re.compile(rf"\b{re.escape(assigned.group(1))}\b")
        follow = [lines[i] for i in range(line_index + 1, min(len(lines), line_index + 1 + FOLLOW_LINES)) if local.search(lines[i])]
        text = "\n".join([text, *follow])
    calls, access = _calls(text)
    return Use(file=file, line=line_index + 1, calls=calls, access=access, in_class=_class_at(lines, line_index),
               snippet=_snippet(lines, line_index), in_method=_method_at(lines, line_index))


def _block_end(lines: list[str], index: int) -> int:
    """The last line of the block holding line `index`: where its closing brace is reached."""
    balance = 0
    for i in range(index, len(lines)):
        line = lines[i].split("//", 1)[0]
        balance += line.count("{") - line.count("}")
        if balance < 0:
            return i
    return len(lines) - 1


def _uses_of(index: SourceIndex, pattern: re.Pattern, files: list[str], skip: tuple[str, int] | None = None,
             within: tuple[int, int] | None = None) -> list[Use]:
    uses = []
    for file in sorted(files):
        for i, line in enumerate(index.files.get(file, [])):
            if within and not within[0] <= i <= within[1]:
                continue
            if (file, i + 1) == skip or not pattern.search(line):
                continue
            uses.append(_use(index, file, i))
            if len(uses) >= MAX_USES:
                return uses
    return uses


def _options_class(index: SourceIndex, section: str) -> tuple[str, str] | None:
    """(class name, file) of the options class bound to `section`: `SectionName = "Archive"` inside it, or
    `GetSection("Archive")` bound to it (`Configure<ArchiveSettings>(...GetSection("Archive"))`)."""
    literal = f'"{section}"'
    for file in index.containing(literal):
        lines = index.files[file]
        for i, line in enumerate(lines):
            if literal not in line:
                continue
            if re.search(r"\bSectionName\b", line):
                name = _class_at(lines, i)
                if name:
                    return name, file
            bound = re.search(r"Configure<\s*([A-Za-z_]\w*)\s*>\s*\([^)]*GetSection\(\s*" + re.escape(literal), line)
            if bound:
                return bound.group(1), file
    return None


def find_usage(index: SourceIndex, *, path_file: str, line: int | None, key: str | None,
               declaring_type: str | None) -> Usage:
    """How the path found in `path_file` (at `line`, under configuration `key` or in C# type `declaring_type`) is
    used."""
    if path_file.endswith(".cs"):
        return _code_usage(index, path_file, line, declaring_type)
    if not key:
        return Usage(found_by=None, code_name=None, uses=[])

    # Both ways a key is read are searched and their uses kept together: a test helper may name the whole key
    # while the application reads it through its options class.
    found_by, code_name = None, None

    # Through an options class: the section is every part but the last, the property the last part.
    by_options: list[Use] = []
    parts = [p for p in re.split(r"[:@]", key) if p]
    for cut in range(len(parts) - 1, 0, -1):
        section, prop = ":".join(parts[:cut]), parts[cut]
        bound = _options_class(index, section)
        if bound:
            code_name = bound[0]
            by_options = _uses_of(index, re.compile(rf"\.{re.escape(prop)}\b"), index.containing(code_name))
            found_by = "options-class"
            break

    # The whole key, as a configuration lookup or an environment variable name.
    exact = _uses_of(index, re.compile(re.escape(f'"{key}"')), index.containing(f'"{key}"'))
    if exact and found_by is None:
        environment = any("GetEnvironmentVariable" in index.files[u.file][u.line - 1] for u in exact)
        found_by = "environment-variable" if environment else "config-key"

    seen, uses = set(), []
    for use in by_options + exact:
        if (use.file, use.line) not in seen:
            seen.add((use.file, use.line))
            uses.append(use)
    if uses:
        return Usage(found_by=found_by, code_name=code_name, uses=uses[:MAX_USES])
    return _outside_the_code(index, path_file, line, key)


def _outside_the_code(index: SourceIndex, path_file: str, line: int | None, key: str) -> Usage:
    """A configuration value the C# code does not name: used by IIS, or an environment variable read by its name or by a
    library named after it; else not used."""
    if key.startswith("aspNetCore@") and PurePath(path_file).name.lower() == "web.config":
        return Usage(found_by="host", code_name=None,
                     uses=[Use(file=path_file, line=line or 1, calls=[], access=[], in_class=None, used_by=IIS)])
    name = re.split(r"[:@]", key)[-1]
    if not ENVIRONMENT_NAME.fullmatch(name):
        return Usage(found_by=None, code_name=None, uses=[])
    by_name = _uses_of(index, re.compile(re.escape(f'"{name}"')), index.containing(f'"{name}"'))
    if by_name:
        return Usage(found_by="environment-variable", code_name=None, uses=by_name)
    words = name.split("_")
    for n in range(len(words), 1, -1):                 # the longest name first, never one word alone
        camel = "".join(w.capitalize() for w in words[:n])
        call = re.compile(rf"\b(\w*{re.escape(camel)}\w*)\s*\(")
        uses = _uses_of(index, call, index.containing(camel))
        if uses:
            for use in uses:
                called = call.search(index.files[use.file][use.line - 1])
                use.used_by = f"library: {called.group(1)}()" if called else "library"
            return Usage(found_by="library", code_name=None, uses=uses)
    return Usage(found_by=None, code_name=None, uses=[])


def _code_usage(index: SourceIndex, path_file: str, line: int | None, declaring_type: str | None) -> Usage:
    lines = index.files.get(path_file)
    if not lines or not line or line > len(lines):
        return Usage(found_by=None, code_name=None, uses=[])
    declaration = lines[line - 1]
    own = _use(index, path_file, line - 1)
    named = ASSIGNED_NAME.search(declaration)
    if not named:
        built = DECLARED_NAME.match(declaration)
        if not built or built.group(1) in NOT_METHODS:
            return Usage(found_by="literal", code_name=None, uses=[own])
        name = built.group(1)
        # A local is used only in its own block; a field anywhere in its file.
        scope = (line - 1, _block_end(lines, line - 1)) if _method_at(lines, line - 1) else None
        here = _uses_of(index, re.compile(rf"\b{re.escape(name)}\b"), [path_file], skip=(path_file, line), within=scope)
        uses = ([own] if own.calls else []) + here
        return Usage(found_by="code-name", code_name=name, uses=(uses or [own])[:MAX_USES])

    name = named.group(1)
    here = _uses_of(index, re.compile(rf"\b{re.escape(name)}\b"), [path_file], skip=(path_file, line))
    elsewhere = []
    if declaring_type:
        qualified = f"{declaring_type}.{name}"
        elsewhere = _uses_of(index, re.compile(re.escape(qualified)),
                             [f for f in index.containing(qualified) if f != path_file])
    uses = ([own] if own.calls else []) + here + elsewhere
    return Usage(found_by="code-name", code_name=name, uses=uses[:MAX_USES])
