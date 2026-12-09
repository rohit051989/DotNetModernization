"""Runs the npm pack's code analyzer (analyzer/analyze.mjs, the TypeScript compiler API) and returns what it found.

Standard library only. Read-only against the repository. The analyzer is a separate Node process, so a machine without
Node or without the `typescript` package gets `AnalyzerUnavailable` with the reason, and nothing else is affected.

Four steps of one scan read the same document (fingerprinting, outbound calls, tests, impact). With `cache_dir` (the
scan's run folder) the first one writes it to `<cache_dir>/npm-analyzer/` and the others read it back, so Node parses the
repository once per scan. The document is reused only while nothing it was made from has changed: the key is a digest of
the analyzer script, the TypeScript version, and the path, size and modification time of every source file the
analyzer reads (the same folders skipped and extensions read as analyze.mjs).
"""
import hashlib
import json
import os
import shutil
import subprocess
from pathlib import Path

ANALYZER_DIR = Path(__file__).resolve().parent / "analyzer"
SCRIPT = ANALYZER_DIR / "analyze.mjs"
CACHE_FOLDER = "npm-analyzer"
# analyze.mjs SKIP_DIRS and EXTENSIONS; tests/test_analyzer.py holds the two lists equal.
SKIP_DIRS = frozenset({".git", "node_modules", "dist", "build", "out", "coverage", ".next", ".turbo", ".cache"})
SOURCE_EXTENSIONS = (".js", ".jsx", ".ts", ".tsx", ".mjs", ".cjs")


class AnalyzerUnavailable(RuntimeError):
    """Node or the `typescript` package is not there, or the analyzer could not run."""


def find_node() -> str:
    node = shutil.which("node")
    if not node:
        raise AnalyzerUnavailable("Node.js was not found on PATH; the React code analyzer needs it")
    return node


def _typescript_version() -> str:
    try:
        return json.loads((ANALYZER_DIR / "node_modules" / "typescript" / "package.json").read_text(encoding="utf-8"))["version"]
    except (OSError, ValueError, KeyError):
        return "none"


def cache_key(repo_root: Path) -> str:
    """A digest of what the analyzer's document depends on: its script, TypeScript, and the repository's source files."""
    digest = hashlib.sha256()
    digest.update(SCRIPT.read_bytes())
    digest.update(_typescript_version().encode("utf-8"))
    root = Path(repo_root)
    for folder, dirs, files in os.walk(root):
        dirs[:] = sorted(d for d in dirs if d.lower() not in SKIP_DIRS)
        for name in sorted(files):
            lower = name.lower()
            if not lower.endswith(SOURCE_EXTENSIONS) or lower.endswith(".d.ts"):
                continue
            path = Path(folder) / name
            try:
                stat = path.stat()
            except OSError:
                continue
            digest.update("|".join((path.relative_to(root).as_posix(), str(stat.st_size), str(stat.st_mtime_ns), "")).encode("utf-8"))
    return digest.hexdigest()


def analyze(repo_root: Path, *, timeout_seconds: int = 600, extra_env: dict | None = None,
            cache_dir: str | Path | None = None) -> dict:
    """The analyzer's document: {analyzer_version, typescript_version, signals, calls, modules, failures}.

    With `cache_dir`, a document an earlier step of the same scan wrote for the same files is read back instead of
    running Node again. `extra_env` is a test seam (the steps pass none); a run with it never uses or fills the cache."""
    cached = None
    if cache_dir is not None and not extra_env:
        cached = Path(cache_dir) / CACHE_FOLDER / f"{cache_key(repo_root)}.json"
        try:
            return json.loads(cached.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            pass
    document = _run(repo_root, timeout_seconds, extra_env)
    if cached is not None:
        try:
            cached.parent.mkdir(parents=True, exist_ok=True)
            partial = cached.with_suffix(".tmp")
            partial.write_text(json.dumps(document, separators=(",", ":")), encoding="utf-8")
            os.replace(partial, cached)
        except OSError:
            pass                                    # a cache that cannot be written only costs a later step a run
    return document


def _run(repo_root: Path, timeout_seconds: int, extra_env: dict | None) -> dict:
    node = find_node()
    env = {**os.environ, **(extra_env or {})}
    try:
        completed = subprocess.run([node, str(SCRIPT), str(repo_root)], capture_output=True, text=True,
                                   encoding="utf-8", timeout=timeout_seconds, env=env, cwd=str(ANALYZER_DIR))
    except subprocess.TimeoutExpired as exc:
        raise AnalyzerUnavailable(f"the React code analyzer did not finish within {timeout_seconds} s") from exc
    except OSError as exc:
        raise AnalyzerUnavailable(f"the React code analyzer could not start: {exc}") from exc
    if completed.returncode != 0:
        detail = (completed.stderr or completed.stdout).strip().splitlines()
        missing = "Cannot find module 'typescript'" in (completed.stderr or "")
        raise AnalyzerUnavailable(
            "the `typescript` package is not installed for the React code analyzer (run `npm ci` in "
            f"{ANALYZER_DIR})" if missing else f"the React code analyzer failed: {detail[-1] if detail else completed.returncode}")
    try:
        return json.loads(completed.stdout)
    except ValueError as exc:
        raise AnalyzerUnavailable(f"the React code analyzer printed something that is not JSON: {exc}") from exc
