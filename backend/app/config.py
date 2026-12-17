"""The platform's settings, from the environment and backend/.env (gitignored; .env.example is committed).

The database (01-ENVIRONMENT-SETUP.md section 10): where it is comes from configuration — DB_HOST, DB_PORT,
DB_NAME and DB_SCHEMA (every table, sequence and the migration version table live in that schema, `public` by
default). Who connects comes only from the environment: DB_USER and DB_PASSWORD, which a gitignored .env may
supply. They are handed to PostgreSQL's client libraries as PGUSER and PGPASSWORD in this process's environment,
which the step programs inherit, and are never put in a connection URL, a step's context, a log or a file. A
connection error never echoes them (app.db).
"""
import os
import re
from enum import Enum
from pathlib import Path
from urllib.parse import quote

from pydantic import AliasChoices, Field, SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


BACKEND_DIR = Path(__file__).resolve().parents[1]
ENV_FILE = BACKEND_DIR / ".env"
SCHEMA_NAME = re.compile(r"^[a-z_][a-z0-9_]{0,62}$")


class TechStackId(str, Enum):
    """The tech stacks ENABLED_TECH_STACKS may name: the only spellings it accepts. .NET is built in and always on; every
    other member is a pack, `techstacks/<value>/` at the platform root (tests/test_techstacks.py holds the two lists equal).
    A new pack adds its member here."""
    DOTNET = "dotnet"
    NPM = "npm"


def parse_tech_stacks(value: str) -> tuple[TechStackId, ...]:
    """ENABLED_TECH_STACKS as members of TechStackId: .NET first and always, then the others named, sorted, once each.
    Case and spaces around a name do not matter; empty means .NET only. A name that is not a member is refused, naming
    the accepted ones, so a misspelling stops the backend at startup instead of quietly switching a stack off."""
    names = {part.strip().lower() for part in value.split(",") if part.strip()}
    allowed = {member.value: member for member in TechStackId}
    unknown = sorted(names - allowed.keys())
    if unknown:
        raise ValueError(f"ENABLED_TECH_STACKS names {', '.join(map(repr, unknown))}, which is not a tech stack: use "
                         f"{', '.join(allowed)} (comma-separated; .NET is always on) in backend/.env")
    return (TechStackId.DOTNET, *sorted(allowed[n] for n in names - {TechStackId.DOTNET.value}))


def _default_platform_root() -> str:
    # backend/app/config.py -> backend/app -> backend -> repository root.
    return str(Path(__file__).resolve().parents[2])


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=ENV_FILE, extra="ignore")

    # The database. Configuration: where it is. Environment only: who connects.
    db_host: str = "localhost"
    db_port: int = 5432
    db_name: str
    db_schema: str = "public"
    db_user: str | None = None
    db_password: SecretStr | None = None

    api_host: str = "127.0.0.1"
    api_port: int = 8000
    cors_origins: str = "http://localhost:5173"
    # Where every engagement's run output, verifications, conversions and experiments live: engagement data, never
    # the repository's. It must be outside the repository (01-ENVIRONMENT-SETUP.md section 9): a relative value is
    # resolved against backend/, and one that lands inside the repository is refused. Read it through runs_path.
    runs_dir: str
    # Where repositories registered by their git URL are cloned by default: <REPOS_DIR>\<engagement>\<repository>.
    # Optional: unset, the registration form asks for the target folder. A short absolute path, outside the
    # repository and outside RUNS_DIR (docs/VDI-SETUP.md: Registering a client repository). Read it through repos_path.
    repos_dir: str = ""
    # Time limits for every step (app.workflow.time_limits): the time limit, and the stall limit — how long a running
    # step may report no new progress before it is stopped as stalled. Optional, with these defaults; per-step and
    # per-repository overrides live in the database (python -m app.workflow.time_limits).
    step_timeout_seconds: int = 3600
    step_stall_seconds: int = 900
    # How many items a list shows before "Show more", and the size above which a list gets a filter box: one number
    # for both, so the UI and every server-paged list agree (app.results.paging, the UI's LimitedList and PagedList).
    # Optional, default 10. The UI reads it from /api/health. At most 500, the most one request may ask for.
    list_page_size: int = Field(default=10, ge=1, le=500)
    # A step that waits for something outside the platform (the LLM category mapping's answers): how often this
    # backend checks whether it is resolved (app.workflow.waiting), and how many days the LLM step waits before the
    # execution continues without its answers. Optional, with these defaults.
    waiting_poll_seconds: int = 60
    llm_mapping_wait_days: float = 3
    # Inside a step: how long loading one project, and analysing one file, may take before it is recorded as "not
    # checked" with the reason and the step carries on.
    step_project_seconds: int = 300
    step_file_seconds: int = 60
    # How many calls deep outbound-invocation-inventory follows an inbound operation's code to the backend calls it
    # makes ("Inbound operations -> backend calls", 29-ENTRY-POINT-AND-OUTBOUND-INVENTORIES.md). Optional; a path deeper
    # than this is recorded as not followed, never guessed.
    backend_reach_max_depth: int = 12
    # What this deployment is. The platform ships to each client as code and that client's data
    # lives only in its database, so the default is a client deployment. Only an explicit
    # DEPLOYMENT=demo lets the demo reset (app.seed.reset_demo) clear engagements and repositories.
    deployment: str = "client"
    artifact_inline_max_bytes: int = 5 * 1024 * 1024

    # Package sources (the client network, 01-ENVIRONMENT-SETUP.md section 10). The platform's own dependencies
    # install from these (scripts/bootstrap.ps1, read by app.preflight); empty means the public default. Dependency
    # assessment's comparison of a client feed with nuget.org can be switched off where nuget.org is unreachable.
    pip_index_url: str = ""
    npm_registry: str = ""
    nuget_sources: str = ""              # comma-separated: feed URLs or local folders for the step programs' restore
    compare_public_nuget_feed: bool = True
    # code-analysis (docs/38-UNUSED-CODE-AND-VULNERABILITY-ANALYSIS.md Part K): on by default; off, the step completes and every project is
    # listed as not checked, with that reason. The per-file time limit, in seconds (applied per project as this
    # times its file count). Its security pass (Part E) is on by default too; off, the Security section says so and
    # the security item is not checked. Its public-code pass (Part N) is on by default as well: public code with no
    # reference in the solution, reported as possible unused code; off, that part of the Unused code section says so.
    #
    # Named CODE_ANALYSIS_* until the step was renamed (17-LIFECYCLE-STEPS.md v2.7). Those names still work, so an
    # upgrade never requires editing .env (CLAUDE.md rule 15); the backend logs which of them are still in use at
    # start-up, and RENAMED_SETTINGS below is what it reads.
    unused_code_and_vulnerability_analysis_enabled: bool = Field(
        default=True, validation_alias=AliasChoices(
            "UNUSED_CODE_AND_VULNERABILITY_ANALYSIS_ENABLED", "CODE_ANALYSIS_ENABLED"))
    unused_code_and_vulnerability_analysis_file_seconds: int = Field(
        default=25, validation_alias=AliasChoices(
            "UNUSED_CODE_AND_VULNERABILITY_ANALYSIS_FILE_SECONDS", "CODE_ANALYSIS_FILE_SECONDS"))
    unused_code_and_vulnerability_analysis_security: bool = Field(
        default=True, validation_alias=AliasChoices(
            "UNUSED_CODE_AND_VULNERABILITY_ANALYSIS_SECURITY", "CODE_ANALYSIS_SECURITY"))
    unused_code_and_vulnerability_analysis_public: bool = Field(
        default=True, validation_alias=AliasChoices(
            "UNUSED_CODE_AND_VULNERABILITY_ANALYSIS_PUBLIC", "CODE_ANALYSIS_PUBLIC"))
    # One login for the feeds an engagement lists in its Artifactory tab that NuGet.config does not already
    # authenticate (docs/39-ARTIFACTORY.md): a token, or a username and password. Optional; environment or backend/.env
    # only, never the database. Like DB_PASSWORD they reach the step programs as ARTIFACTORY_TOKEN, ARTIFACTORY_USERNAME
    # and ARTIFACTORY_PASSWORD in this process's environment, where Fingerprinting.Dependencies' ArtifactoryLogin, the
    # one place that authenticates a call to an artifactory, reads them. An empty token counts as not set.
    artifactory_token: SecretStr | None = None
    artifactory_username: str | None = None
    artifactory_password: SecretStr | None = None

    # A .NET installed per user (docs/VDI-SETUP.md: Account settings). When set, this folder goes first on PATH and becomes
    # DOTNET_ROOT for this process and so for every process it starts: the step programs (which find their runtime
    # through DOTNET_ROOT), the package step's and the verifier's dotnet builds and tests. Unset: the dotnet on PATH,
    # with the runtime found as usual.
    dotnet_root: str = ""
    # The Python interpreter bootstrap and preflight use (scripts/bootstrap.ps1, scripts/preflight.py); the backend
    # itself always runs in backend/.venv. Unset: python on PATH.
    python: str = ""

    # File links in Visual Studio (app.editors, 04-FRONTEND-SPEC.md "File links"). Both optional. VISUAL_STUDIO=off
    # removes the option; VISUAL_STUDIO_PATH names one devenv.exe to use, in place of what vswhere finds.
    visual_studio: str = ""
    visual_studio_path: str = ""

    # The tech stacks the platform works with (app.techstacks, docs/REACT-SUPPORT-IMPACT.html "Packaging, isolation and
    # the kill switch"): comma-separated members of TechStackId, for example "dotnet,npm". .NET is always on, named or
    # not, so "npm" and "" (.NET only, exactly as before) keep working. Any other name is refused at startup. The
    # environment value overrides backend/.env; removing a stack is the rollback for one that misbehaves. It stops new
    # registrations and rescans of that stack and deletes nothing. Read it through tech_stacks.
    enabled_tech_stacks: str = TechStackId.DOTNET.value

    # Sign-in (app.auth): a session ends after this many minutes without a request. Optional.
    session_idle_minutes: int = 240
    # Central results (app.results): how many of each kind of result the database keeps per repository (and per
    # engagement for the estate's), newest first. Older ones are pruned; run folders are never touched. Optional.
    results_keep: int = 3

    # External preparation (app.engine.external; 36-COPILOT-ENHANCED-CONVERSION "Stages before the conversion"): a
    # skill installed on this machine, configured here and never named in code, that a person runs from the Conversion
    # tab's runbook after the review. All optional; off unless enabled. The display name names it in the UI and the
    # runbook; the plugins (comma-separated) and the skill are what preflight looks for; the two prompts are read from
    # files outside every repository, never stored here.
    external_preparation_enabled: bool = False
    external_preparation_name: str = ""
    external_preparation_plugins: str = ""
    external_preparation_skill: str = ""
    external_preparation_prompt_file: str = ""
    external_conversion_prompt_file: str = ""

    # Conversion modes (app.engine.modes; 36-COPILOT-ENHANCED-CONVERSION Part Q, "Conversion modes"): comma-separated,
    # of ai-assistant (GitHub Copilot's and Claude Code's inputs, one mode) and an installation-specific extension's id
    # (only its inputs; it must be present and enabled). Optional: unset, the feature is off and every conversion is
    # prepared with every input set, as before. With several, a person chooses one per action; with one, it is used.
    # Preflight refuses an unknown value or an extension that is not enabled.
    conversion_modes: str = ""

    # The single machine this platform runs on (CLAUDE.md's operating model).
    # A relative `command` or `cwd` in a process-adapter step's adapter_config
    # is resolved against this, never against the backend process's own
    # working directory — see 11-STEP-CONTRACT.md's "process" adapter section.
    # Defaults to the repository root two levels above this file; override in
    # .env only if the backend package is ever relocated relative to the repo.
    platform_root: str = Field(default_factory=_default_platform_root)

    @field_validator("db_schema")
    @classmethod
    def _schema_name(cls, value: str) -> str:
        if not SCHEMA_NAME.match(value):
            raise ValueError(f"DB_SCHEMA {value!r} is not a plain lower-case schema name ([a-z_][a-z0-9_]*)")
        return value

    @field_validator("enabled_tech_stacks")
    @classmethod
    def _tech_stack_names(cls, value: str) -> str:
        return ",".join(member.value for member in parse_tech_stacks(value))

    @model_validator(mode="after")
    def _no_url_with_credentials(self) -> "Settings":
        if os.environ.get("DATABASE_URL") or (ENV_FILE.exists() and re.search(
                r"(?m)^\s*DATABASE_URL\s*=", ENV_FILE.read_text(encoding="utf-8", errors="replace"))):
            raise ValueError("DATABASE_URL is no longer read: set DB_HOST, DB_PORT, DB_NAME and DB_SCHEMA in "
                             "backend/.env, and DB_USER and DB_PASSWORD in the environment or backend/.env "
                             "(docs/VDI-SETUP.md: backend\\.env)")
        return self

    @property
    def runs_path(self) -> Path:
        """runs_dir as an absolute path, the same whatever the working directory. Refused inside the repository."""
        path = Path(self.runs_dir)
        path = path if path.is_absolute() else (BACKEND_DIR / path).resolve()
        if path.resolve().is_relative_to(Path(self.platform_root).resolve()):
            raise ValueError(f"RUNS_DIR {path} is inside the repository: engagement data must live outside it "
                             "(set RUNS_DIR in backend/.env; 01-ENVIRONMENT-SETUP.md section 9)")
        return path

    @property
    def repos_path(self) -> Path | None:
        """repos_dir as an absolute path, or None when unset. Refused inside the repository or inside RUNS_DIR: the
        clones are the client's repositories, kept apart from the platform's code and its run output."""
        if not self.repos_dir.strip():
            return None
        path = Path(self.repos_dir.strip())
        if not path.is_absolute():
            raise ValueError(f"REPOS_DIR {path} is not an absolute path (docs/VDI-SETUP.md: backend\\.env)")
        if path.resolve().is_relative_to(Path(self.platform_root).resolve()):
            raise ValueError(f"REPOS_DIR {path} is inside the platform's folder: clone the client's repositories "
                             "outside it (docs/VDI-SETUP.md: backend\\.env)")
        if path.resolve().is_relative_to(self.runs_path.resolve()):
            raise ValueError(f"REPOS_DIR {path} is inside RUNS_DIR: keep the clones apart from the run output "
                             "(docs/VDI-SETUP.md: backend\\.env)")
        return path

    @property
    def database_url(self) -> str:
        """The connection URL, without credentials: host, port, database, and the schema as the connection's
        search_path. PGUSER and PGPASSWORD supply the credentials (apply_credentials)."""
        return database_url(self.db_schema, self)

    @property
    def cors_origins_list(self) -> list[str]:
        return [origin.strip() for origin in self.cors_origins.split(",") if origin.strip()]

    @property
    def tech_stacks(self) -> tuple[TechStackId, ...]:
        """Every switched-on tech stack: .NET first, then the others sorted."""
        return parse_tech_stacks(self.enabled_tech_stacks)

    @property
    def enabled_tech_stacks_list(self) -> list[str]:
        """The switched-on stacks other than .NET (which is always on), as sorted ids: the packs to load."""
        return [member.value for member in self.tech_stacks if member is not TechStackId.DOTNET]

    @property
    def nuget_sources_list(self) -> list[str]:
        return [s.strip() for s in self.nuget_sources.split(",") if s.strip()]

    def secrets(self) -> list[str]:
        """The values no message may show: the username and the password."""
        return [v for v in (self.db_user, self.db_password.get_secret_value() if self.db_password else None,
                            self.artifactory_password.get_secret_value() if self.artifactory_password else None) if v]


def database_url(schema: str, s: "Settings | None" = None) -> str:
    """A credential-free URL for `schema` in the configured database: the platform's own schema, or a scratch one."""
    s = s or settings
    if not SCHEMA_NAME.match(schema):
        raise ValueError(f"{schema!r} is not a plain lower-case schema name")
    return (f"postgresql+psycopg://{quote(s.db_host)}:{s.db_port}/{quote(s.db_name)}"
            f"?options={quote(f'-csearch_path={schema}', safe='')}")


def artifactory_method(token: str | None, username: str | None, password: str | None) -> str:
    """Which artifactory login is configured, named as ArtifactoryLogin.Configured names it: "token" (it wins over a
    username and password), "username and password" or "none". Never a value. An empty token counts as not set."""
    if token and token.strip():
        return "token"
    if username and password is not None:
        return "username and password"
    return "none"


def apply_credentials(s: "Settings") -> None:
    """DB_USER and DB_PASSWORD into this process's environment as PGUSER and PGPASSWORD, which libpq (psycopg) and
    the step programs read. The only place they go."""
    if s.db_user:
        os.environ["PGUSER"] = s.db_user
    if s.db_password:
        os.environ["PGPASSWORD"] = s.db_password.get_secret_value()
    # The feed login from backend/.env, for the step programs (a value already in the environment is what was read).
    if s.artifactory_token and s.artifactory_token.get_secret_value().strip():
        os.environ["ARTIFACTORY_TOKEN"] = s.artifactory_token.get_secret_value().strip()
    if s.artifactory_username:
        os.environ["ARTIFACTORY_USERNAME"] = s.artifactory_username
    if s.artifactory_password:
        os.environ["ARTIFACTORY_PASSWORD"] = s.artifactory_password.get_secret_value()


# The .NET SDK the platform runs (builds, tests, the step programs) contacts nothing of its own accord: no usage
# telemetry, no workload update check, and no first-run ASP.NET development certificate, which would be written to
# the user's certificate store (CLAUDE.md rule 14). Set for this process and every process it starts; an explicit
# value in the environment wins. The only destinations left are the database and the package feeds
# (01-ENVIRONMENT-SETUP.md section 10).
QUIET_DOTNET = {
    "DOTNET_CLI_TELEMETRY_OPTOUT": "1",
    "DOTNET_NOLOGO": "1",
    "DOTNET_CLI_WORKLOAD_UPDATE_NOTIFY_DISABLE": "1",
    "DOTNET_SKIP_FIRST_TIME_EXPERIENCE": "1",
    "DOTNET_GENERATE_ASPNET_CERTIFICATE": "false",
}


def quiet_dotnet() -> None:
    for name, value in QUIET_DOTNET.items():
        os.environ.setdefault(name, value)


def apply_dotnet_root(s: "Settings") -> None:
    """DOTNET_ROOT, when set, for this process and every process it starts: the folder first on PATH, so `dotnet`
    is that SDK's, and DOTNET_ROOT, so the framework-dependent step programs find that runtime. Refuses a folder
    without dotnet.exe, rather than letting builds quietly use another SDK."""
    if not s.dotnet_root:
        return
    root = Path(s.dotnet_root)
    if not (root / ("dotnet.exe" if os.name == "nt" else "dotnet")).is_file():
        raise ValueError(f"DOTNET_ROOT {root} has no dotnet executable: set it to the folder the .NET SDK was installed "
                         "into (docs/VDI-SETUP.md: Account settings), or leave it empty")
    os.environ["DOTNET_ROOT"] = str(root)
    path = [p for p in os.environ.get("PATH", "").split(os.pathsep) if p and Path(p) != root]
    os.environ["PATH"] = os.pathsep.join([str(root), *path])


def apply_tech_stacks(s: "Settings") -> None:
    """ENABLED_TECH_STACKS, as the backend reads it (the environment over backend/.env), into the environment of every
    step program, which cannot read backend/.env (discovery/stacks.py in solution-discovery). Normalised, so an empty
    value, the default, stays empty."""
    os.environ["ENABLED_TECH_STACKS"] = ",".join(s.enabled_tech_stacks_list)


# The settings the v2.7 rename gave a new name, old name -> new name (CLAUDE.md rule 15: both work).
RENAMED_SETTINGS = {
    "CODE_ANALYSIS_ENABLED": "UNUSED_CODE_AND_VULNERABILITY_ANALYSIS_ENABLED",
    "CODE_ANALYSIS_FILE_SECONDS": "UNUSED_CODE_AND_VULNERABILITY_ANALYSIS_FILE_SECONDS",
    "CODE_ANALYSIS_SECURITY": "UNUSED_CODE_AND_VULNERABILITY_ANALYSIS_SECURITY",
    "CODE_ANALYSIS_PUBLIC": "UNUSED_CODE_AND_VULNERABILITY_ANALYSIS_PUBLIC",
}


def settings_under_their_old_name() -> dict[str, str]:
    """Which renamed settings this machine still sets by their old name, old -> new. They are read as before; the
    backend says so once at start-up so a person can tidy .env when it suits them, never because it must."""
    set_here = {k.upper() for k in os.environ}
    try:
        for line in ENV_FILE.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                set_here.add(line.split("=", 1)[0].strip().upper())
    except OSError:
        pass
    return {old: new for old, new in RENAMED_SETTINGS.items() if old in set_here and new not in set_here}


settings = Settings()
apply_credentials(settings)
apply_tech_stacks(settings)
quiet_dotnet()
apply_dotnet_root(settings)
