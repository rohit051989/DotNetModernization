"""Asks the npm registry the machine is configured for what it says about a package: its latest version and which versions
it marks deprecated (docs/DATA-MODEL-MULTI-TECH-STACK.html; the user's decision: the configured registry or mirror).

The registry is the one `npm` itself would use, found the way npm finds it: the `NPM_CONFIG_REGISTRY` environment
variable, then the project's `.npmrc`, then the user's, then registry.npmjs.org; a scope can name its own
(`@acme:registry=...`). A token for a registry (`//host/path/:_authToken=...`) is sent to that registry only and is
never logged or stored: what is stored of a registry is its address without credentials (`normalised`).

Standard library only. A registry that cannot be reached is `Unavailable`, which the caller reports; it is never a crash
and never a silent "up to date".
"""
import json
import os
import re
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass, field
from pathlib import Path

DEFAULT_REGISTRY = "https://registry.npmjs.org/"
ABBREVIATED = "application/vnd.npm.install-v1+json"


class Unavailable(Exception):
    """The registry could not be asked, or did not answer with something readable.

    `unreachable` is True when the registry could not be reached at all (no connection, a timeout): asking it about the
    next package would only wait out the same timeout, so the caller stops asking it for the rest of the run."""

    def __init__(self, message: str, unreachable: bool = False):
        super().__init__(message)
        self.unreachable = unreachable


@dataclass(frozen=True)
class PackageInfo:
    name: str
    latest: str | None
    versions: dict[str, str | None]            # version -> its deprecation message, None when not deprecated
    registry: str                               # normalised: no credentials, no query


@dataclass
class Config:
    default_registry: str = DEFAULT_REGISTRY
    scoped: dict[str, str] = field(default_factory=dict)         # "@acme" -> registry url
    tokens: dict[str, str] = field(default_factory=dict)         # "//host/path/" -> token

    def registry_for(self, package: str) -> str:
        scope = package.split("/", 1)[0] if package.startswith("@") else None
        url = self.scoped.get(scope) if scope else None
        return (url or self.default_registry).rstrip("/") + "/"

    def token_for(self, registry_url: str) -> str | None:
        parsed = urllib.parse.urlparse(registry_url)
        wanted = f"//{parsed.netloc}{parsed.path}".rstrip("/") + "/"
        best = None
        for prefix, token in self.tokens.items():
            if wanted.startswith(prefix) and (best is None or len(prefix) > len(best[0])):
                best = (prefix, token)
        return best[1] if best else None


def normalised(url: str) -> str:
    """The registry's address without credentials, query or fragment, and with no trailing slash."""
    parsed = urllib.parse.urlparse(url)
    host = parsed.hostname or ""
    if parsed.port:
        host += f":{parsed.port}"
    return f"{parsed.scheme}://{host}{parsed.path}".rstrip("/")


_NPMRC: dict[str, tuple[int, list[str]]] = {}   # path -> (mtime_ns, lines): a workspace's root .npmrc is read once


def _npmrc_lines(path: Path) -> list[str]:
    try:
        stamp = path.stat().st_mtime_ns
    except OSError:
        return []
    key = str(path)
    cached = _NPMRC.get(key)
    if cached is None or cached[0] != stamp:
        try:
            cached = (stamp, path.read_text(encoding="utf-8-sig").splitlines())
        except OSError:
            cached = (stamp, [])
        _NPMRC[key] = cached
    return cached[1]


def _read_npmrc(path: Path, environ) -> dict[str, str]:
    values: dict[str, str] = {}
    for line in _npmrc_lines(path):
        line = line.strip()
        if not line or line.startswith((";", "#")) or "=" not in line:
            continue
        key, value = (part.strip() for part in line.split("=", 1))
        value = re.sub(r"\$\{([^}]+)\}", lambda m: environ.get(m.group(1), ""), value).strip().strip('"')
        values[key] = value
    return values


def configuration(repo_root: Path, project_dir: str = "", environ=None, home: Path | None = None) -> Config:
    """The registry configuration npm would use for the project: environment, then the project's `.npmrc` files (its
    folder, then the repository root), then the user's."""
    environ = os.environ if environ is None else environ
    layers = [_read_npmrc((home or Path.home()) / ".npmrc", environ)]
    root = Path(repo_root)
    folder = root / project_dir if project_dir else root
    layers += [_read_npmrc(root / ".npmrc", environ)]
    if folder != root:
        layers += [_read_npmrc(folder / ".npmrc", environ)]      # the nearest wins: applied last
    config = Config()
    for layer in layers:
        for key, value in layer.items():
            if key == "registry":
                config.default_registry = value
            elif key.endswith(":registry") and key.startswith("@"):
                config.scoped[key.split(":", 1)[0]] = value
            elif key.endswith(":_authToken") and key.startswith("//"):
                config.tokens[key.rsplit(":", 1)[0].rstrip("/") + "/"] = value
    env_registry = environ.get("NPM_CONFIG_REGISTRY") or environ.get("npm_config_registry")
    if env_registry:
        config.default_registry = env_registry
    return config


def lookup(config: Config, package: str, opener=None, timeout: int = 15) -> PackageInfo | None:
    """What the registry says about `package`; None when it does not know the package (404); Unavailable when it
    cannot be asked or answers with something unreadable."""
    registry = config.registry_for(package)
    url = registry + urllib.parse.quote(package, safe="@/").replace("/", "%2f")  # npm writes the slash lowercase
    headers = {"Accept": ABBREVIATED, "User-Agent": "modernization-platform"}
    token = config.token_for(registry)
    if token:
        headers["Authorization"] = f"Bearer {token}"
    request = urllib.request.Request(url, headers=headers)
    try:
        with (opener or urllib.request.build_opener()).open(request, timeout=timeout) as response:
            document = json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as err:
        err.close()
        if err.code == 404:
            return None
        raise Unavailable(f"{normalised(registry)} answered {err.code} for {package}") from None
    except ValueError as err:                       # an answer that is not JSON: the registry is there
        raise Unavailable(f"{normalised(registry)} answered {package} with something unreadable: {err}") from None
    except (urllib.error.URLError, OSError, TimeoutError) as err:
        reason = getattr(err, "reason", err)
        raise Unavailable(f"{normalised(registry)} could not be reached: {reason}", unreachable=True) from None
    versions = {}
    for version, entry in (document.get("versions") or {}).items():
        message = entry.get("deprecated") if isinstance(entry, dict) else None
        versions[version] = (str(message) if message else None)
    return PackageInfo(name=package, latest=(document.get("dist-tags") or {}).get("latest"), versions=versions,
                       registry=normalised(registry))
