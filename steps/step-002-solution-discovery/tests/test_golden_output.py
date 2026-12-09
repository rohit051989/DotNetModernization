"""Golden test: the artifact `solution-discovery` writes for a fixed .NET repository must never change.

This is the safety net for adding other tech stacks (docs/REACT-SUPPORT-IMPACT.html, "Packaging, isolation and the
kill switch"): whatever is added behind the discovery step, a repository with .NET projects only has to produce this
exact file, with the tech-stack switch off and with it on.

No database is used: `database_url` is omitted, which `main.run` supports.

When the output is meant to change (a new artifact version, a new field), regenerate the golden file on purpose and
review the diff like any other change:

    $env:UPDATE_GOLDEN = "1"; python -m unittest tests.test_golden_output
"""

import json
import os
import sys
import tempfile
import unittest
import uuid
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import main as step_main

GOLDEN = Path(__file__).resolve().parent / "golden" / "solution-project-inventory.golden.json"
REPOSITORY_ID = "00000000-0000-4000-8000-0000000000a1"  # fixed: project ids are derived from it

LEGACY_CSPROJ = """<Project ToolsVersion="15.0" xmlns="http://schemas.microsoft.com/developer/msbuild/2003">
  <PropertyGroup>
    <TargetFrameworkVersion>v4.7.2</TargetFrameworkVersion>
    <OutputType>Library</OutputType>
    <RootNamespace>Acme.Core</RootNamespace>
    <AssemblyName>Acme.Core</AssemblyName>
  </PropertyGroup>
</Project>
"""
PACKAGES_CONFIG = """<?xml version="1.0" encoding="utf-8"?>
<packages>
  <package id="Newtonsoft.Json" version="12.0.3" targetFramework="net472" />
</packages>
"""
SDK_WEB = """<Project Sdk="Microsoft.NET.Sdk.Web">
  <PropertyGroup>
    <TargetFramework>net6.0</TargetFramework>
  </PropertyGroup>
  <ItemGroup>
    <PackageReference Include="Serilog" Version="3.1.1" />
    <ProjectReference Include="..\\Core\\Core.csproj" />
  </ItemGroup>
</Project>
"""
SDK_MULTI = """<Project Sdk="Microsoft.NET.Sdk">
  <PropertyGroup>
    <TargetFrameworks>net6.0;net8.0</TargetFrameworks>
  </PropertyGroup>
</Project>
"""
SDK_EXTERNAL = """<Project Sdk="Microsoft.NET.Sdk">
  <PropertyGroup>
    <TargetFramework>net8.0</TargetFramework>
  </PropertyGroup>
  <ItemGroup>
    <ProjectReference Include="..\\..\\..\\Elsewhere\\Elsewhere.csproj" />
  </ItemGroup>
</Project>
"""
VBPROJ = """<Project Sdk="Microsoft.NET.Sdk">
  <PropertyGroup>
    <TargetFramework>net6.0</TargetFramework>
  </PropertyGroup>
</Project>
"""
PROPS = "<Project><PropertyGroup><LangVersion>latest</LangVersion></PropertyGroup></Project>\n"


def _sln(entries):
    lines = ["Microsoft Visual Studio Solution File, Format Version 12.00", "VisualStudioVersion = 17.0.31903.59"]
    for name, raw_path, guid in entries:
        lines.append(f'Project("{{FAE04EC0-301F-11D3-BF4B-00C04F79EFBC}}") = "{name}", "{raw_path}", "{{{guid}}}"')
        lines.append("EndProject")
    return "\n".join(lines) + "\n"


SAMPLE_FILES = {
    "src/Core/Core.csproj": LEGACY_CSPROJ,
    "src/Core/packages.config": PACKAGES_CONFIG,
    "src/Web/Web.csproj": SDK_WEB,
    "src/Multi/Multi.csproj": SDK_MULTI,
    "src/Standalone/Standalone.csproj": SDK_MULTI.replace("net6.0;net8.0", "net8.0").replace("TargetFrameworks", "TargetFramework"),
    "src/External/External.csproj": SDK_EXTERNAL,
    "src/Legacy/Legacy.vbproj": VBPROJ,
    "src/Broken/Broken.csproj": "<Project><Unclosed>",
    "docker-compose.dcproj": "<Project></Project>",
    "frontend/app.esproj": "<Project></Project>",
    "src/Weird/Weird.xproj": "<Project></Project>",
    "Directory.Build.props": PROPS,
    "SolutionA.sln": _sln([
        ("Core", "src\\Core\\Core.csproj", "11111111-1111-1111-1111-111111111111"),
        ("Web", "src\\Web\\Web.csproj", "22222222-2222-2222-2222-222222222222"),
    ]),
    "SolutionB.sln": _sln([
        ("Core", "src\\Core\\Core.csproj", "33333333-3333-3333-3333-333333333333"),
        ("Multi", "src\\Multi\\Multi.csproj", "55555555-5555-5555-5555-555555555555"),
        ("Gone", "src\\Gone\\Gone.csproj", "44444444-4444-4444-4444-444444444444"),
    ]),
    "Dockerfile": "FROM mcr.microsoft.com/dotnet/aspnet:6.0\n",
    "web.config": "<configuration></configuration>\n",
    "appsettings.json": "{}\n",
    "README.md": "# Sample\n",
    ".github/workflows/build.yml": "name: build\n",
    "build/deploy.ps1": "Write-Host deploy\n",
    # a JavaScript project next to the .NET ones: not a .NET project, must not change what is reported for .NET
    "frontend/package.json": '{"name": "web", "dependencies": {"react": "17.0.2"}}\n',
    "frontend/src/index.js": "console.log('hi')\n",
}


def build_sample(root: Path) -> None:
    for relative, text in SAMPLE_FILES.items():
        path = root / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")


def run_discovery(tmp: Path, repo_name: str = "repo", want_result: bool = False) -> dict:
    """Runs the step on the sample repository under `tmp` and returns the artifact it wrote (or the step's result)."""
    repo_root = tmp / repo_name
    repo_root.mkdir()
    build_sample(repo_root)
    result, artifact = run_discovery_on(tmp, repo_root)
    return result if want_result else artifact


def run_discovery_on(tmp: Path, repo_root: Path):
    """Runs the step on the repository at `repo_root`; returns (step result, artifact)."""
    inventory_path = tmp / "repository-inventory.json"
    inventory_path.write_text(json.dumps({"local_path": str(repo_root), "slug": "golden-sample"}), encoding="utf-8")
    output_dir = tmp / "out"
    result = step_main.run({
        "envelope_version": "1.0",
        "step_name": "solution-discovery",
        "step_version": "1.0.0",
        "job_name": "phase0-repository-discovery",
        "job_execution_id": str(uuid.uuid4()),
        "step_execution_id": str(uuid.uuid4()),
        "parameters": {"engagement_id": "golden", "repository_id": REPOSITORY_ID},
        "inputs": {"repository-inventory": {
            "artifact_type": "repository-inventory", "artifact_version": "1.1.0",
            "uri": inventory_path.as_uri(), "checksum": "sha256:0"}},
        "working_dir": str(tmp / "work"),
        "output_dir": str(output_dir),
    })
    assert result["exit_status"] == "COMPLETED", result
    return result, json.loads((output_dir / "solution-project-inventory.json").read_text(encoding="utf-8"))


class GoldenOutputTests(unittest.TestCase):
    def discover(self, **env) -> dict:
        with tempfile.TemporaryDirectory() as tmp, mock.patch.dict(os.environ, env):
            return run_discovery(Path(tmp))

    def test_output_matches_the_golden_file(self):
        artifact = self.discover()
        text = json.dumps(artifact, sort_keys=True, indent=2, ensure_ascii=False) + "\n"
        if os.environ.get("UPDATE_GOLDEN") == "1":
            GOLDEN.parent.mkdir(parents=True, exist_ok=True)
            GOLDEN.write_text(text, encoding="utf-8")
        self.assertEqual(text, GOLDEN.read_text(encoding="utf-8"),
                         "the .NET discovery output changed; if on purpose, regenerate the golden file and review the diff")

    def test_a_repository_with_dotnet_and_react_projects_is_dotnet_only_and_says_so(self):
        # One tech stack per repository (for now): the sample holds .NET projects and frontend/package.json.
        off = self.discover()
        on = self.discover(ENABLED_TECH_STACKS="npm")
        self.assertEqual(off, on)  # the React project is left out: the artifact is the .NET one, byte for byte
        self.assertNotIn("stack_projects", on)
        mixed = [d for d in self.run_diagnostics(ENABLED_TECH_STACKS="npm") if d["code"] == "MIXED_TECH_STACKS"]
        self.assertEqual(len(mixed), 1)
        self.assertIn("frontend/package.json", mixed[0]["message"])
        self.assertNotIn("MIXED_TECH_STACKS", [d["code"] for d in self.run_diagnostics()])

    def test_a_tech_stack_with_no_pack_is_reported_and_dotnet_is_unaffected(self):
        with tempfile.TemporaryDirectory() as tmp, mock.patch.dict(os.environ, {"ENABLED_TECH_STACKS": "java"}):
            repo = Path(tmp)
            artifact = run_discovery(repo)
        self.assertEqual(artifact, self.discover())
        codes = [d["code"] for d in self.run_diagnostics(ENABLED_TECH_STACKS="java")]
        self.assertEqual(codes.count("TECH_STACK_PACK_PROBLEM"), 1)
        self.assertNotIn("TECH_STACK_PACK_PROBLEM", [d["code"] for d in self.run_diagnostics()])

    def run_diagnostics(self, **env):
        with tempfile.TemporaryDirectory() as tmp, mock.patch.dict(os.environ, env):
            return run_discovery(Path(tmp), want_result=True)["diagnostics"]

    def test_a_react_only_repository_is_not_reported_as_empty(self):
        with tempfile.TemporaryDirectory() as tmp, mock.patch.dict(os.environ, {"ENABLED_TECH_STACKS": "npm"}):
            repo = Path(tmp) / "repo"
            repo.mkdir()
            (repo / "package.json").write_text('{"dependencies": {"react": "18.2.0"}}', encoding="utf-8")
            result, artifact = run_discovery_on(Path(tmp), repo)
        self.assertEqual(result["exit_status"], "COMPLETED")
        self.assertIn("1 project(s) of other tech stacks", result["exit_message"])
        self.assertEqual(artifact["projects"], [])
        self.assertEqual(artifact["stack_projects"][0]["framework"], "react")
        self.assertEqual(result["job_context_updates"], {"tech_stack": "npm"})  # the job's `when:` conditions read it

    def test_a_dotnet_or_mixed_repository_sets_the_job_tech_stack_to_dotnet(self):
        for env in ({}, {"ENABLED_TECH_STACKS": "npm"}):
            with tempfile.TemporaryDirectory() as tmp, mock.patch.dict(os.environ, env):
                result = run_discovery(Path(tmp), want_result=True)
            self.assertEqual(result["job_context_updates"], {"tech_stack": "dotnet"})

    def test_output_does_not_depend_on_where_the_repository_is(self):
        with tempfile.TemporaryDirectory() as a, tempfile.TemporaryDirectory() as b:
            self.assertEqual(run_discovery(Path(a), "one"), run_discovery(Path(b), "a-longer-folder-name"))

    def test_the_javascript_project_is_not_reported_as_a_dotnet_project(self):
        paths = [p["relative_path"] for p in self.discover()["projects"]]
        self.assertNotIn("frontend/package.json", paths)


if __name__ == "__main__":
    unittest.main()
