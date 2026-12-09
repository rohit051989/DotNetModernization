using System.Text.Json;
using Fingerprinting.Analysis;
using Fingerprinting.UnusedCodeAndVulnerabilityAnalysis;
using Fingerprinting.UnusedCodeAndVulnerabilityAnalysis.Cli;
using Fingerprinting.Domain;
using Fingerprinting.StepHost;
using Xunit;

namespace Fingerprinting.Tests;

/// <summary>unused-code-and-vulnerability-analysis — 38-UNUSED-CODE-AND-VULNERABILITY-ANALYSIS.md, phase 1: which projects are listed, the one status each ends in with
/// its reason (Part B2), the artifact against its schema (Part G) and determinism — with a stand-in analyser. The
/// Roslyn analysis itself is <see cref="CodeAnalysisRoslynTests"/>.</summary>
public sealed class CodeAnalysisTests : IDisposable
{
    private static readonly Guid RepositoryId = Guid.Parse("11111111-2222-3333-4444-555555555555");
    private readonly string _out = Path.Combine(Path.GetTempPath(), "code-analysis-tests-" + Guid.NewGuid().ToString("N"));

    public void Dispose()
    {
        if (Directory.Exists(_out)) Directory.Delete(_out, recursive: true);
    }

    private static SolutionProjectInventory Inventory(params InventoryProject[] projects) => new()
    {
        RepositoryId = RepositoryId,
        RepositorySlug = "fixture",
        Projects = projects,
    };

    private static InventoryProject Project(string path, string structuralType, string parseStatus = "success") => new()
    {
        RelativePath = path,
        StructuralType = structuralType,
        ParseStatus = parseStatus,
    };

    private static readonly SolutionProjectInventory Mixed = Inventory(
        Project("src/Web/Web.csproj", "csharp_project"),
        Project("src/Legacy/Legacy.vbproj", "vb_project"),
        Project("src/Model/Model.fsproj", "fsharp_project"),
        Project("src/Broken/Broken.csproj", "csharp_project", "failed"),
        Project("docker-compose.dcproj", "docker_compose_project"),
        Project("client/package.json", "nodejs_project"));

    private static CodeAnalysisOptions Options(bool enabled = true) => new(enabled, Security: false, CodeAnalysisOptions.DefaultFile, null);

    /// <summary>Reports every project it is given as checked, with one finding; or throws for one path.</summary>
    private sealed class StandIn(string? throwFor = null) : IProjectAnalyser
    {
        public List<string> Seen { get; } = [];

        public Task<AnalysedProject> AnalyseAsync(CodeAnalysisInputProject project, string language, CancellationToken ct)
        {
            Seen.Add(project.RelativePath);
            if (project.RelativePath == throwFor) throw new InvalidOperationException("boom");
            return Task.FromResult(new AnalysedProject
            {
                ProjectId = project.ProjectId,
                Path = project.RelativePath,
                Language = language,
                Status = ProjectStatuses.Checked,
                Findings =
                [
                    new CodeFinding
                    {
                        RuleId = "IDE0051", Signal = UnusedCodeRules.Signal, Pass = AnalysisPasses.UnusedCode, Severity = WarningSeverities.Info,
                        Path = project.RelativePath.Replace(".csproj", ".cs").Replace(".vbproj", ".vb"), Line = 3, Column = 17,
                        Member = "Sample.Orders.Recalculate()", Message = "Private member 'Orders.Recalculate' is unused",
                    },
                ],
            });
        }

        public IReadOnlyList<Warning> Warnings { get; } = [new Warning { Code = "RULE_NOT_AVAILABLE", Message = "CA1823 did not run", Severity = "warning" }];
        public IReadOnlyList<AnalyzerAssembly> Analyzers { get; } = [new AnalyzerAssembly { Name = "Microsoft.CodeAnalysis.CSharp.CodeStyle", Version = "5.0.0.0" }];
    }

    private static Task<CodeAnalysisArtifact> Run(SolutionProjectInventory inventory, IProjectAnalyser? analyser, bool enabled = true) =>
        CodeAnalysisPipeline.RunAsync(
            new CodeAnalysisInput(inventory.RepositoryId, inventory.RepositorySlug,
                CodeAnalysisCli.InScope(inventory, path => StandaloneIds.ProjectId(inventory.RepositoryId, path))),
            Options(enabled), analyser, StepProgress.Silent(), CancellationToken.None);

    [Fact]
    public async Task Lists_the_dotnet_projects_only_in_path_order()
    {
        var artifact = await Run(Mixed, new StandIn());

        Assert.Equal(
            new[] { "src/Broken/Broken.csproj", "src/Legacy/Legacy.vbproj", "src/Model/Model.fsproj", "src/Web/Web.csproj" },
            artifact.Projects.Select(p => p.Path).ToArray());
        Assert.All(artifact.Projects, p => Assert.Equal((Guid?)StandaloneIds.ProjectId(RepositoryId, p.Path), p.ProjectId));
    }

    [Fact]
    public async Task Only_csharp_and_vb_projects_that_parsed_reach_the_analyser()
    {
        var analyser = new StandIn();
        var artifact = await Run(Mixed, analyser);
        var byPath = artifact.Projects.ToDictionary(p => p.Path);

        Assert.Equal(new[] { "src/Legacy/Legacy.vbproj", "src/Web/Web.csproj" }, analyser.Seen.ToArray());
        Assert.Equal(ProjectStatuses.Checked, byPath["src/Web/Web.csproj"].Status);
        Assert.Equal(ProjectLanguages.CSharp, byPath["src/Web/Web.csproj"].Language);
        Assert.Equal(ProjectLanguages.VisualBasic, byPath["src/Legacy/Legacy.vbproj"].Language);
        Assert.Equal(CodeAnalysisPipeline.OtherLanguageReason, byPath["src/Model/Model.fsproj"].NotCheckedReason);
        Assert.Contains("parse status 'failed'", byPath["src/Broken/Broken.csproj"].NotCheckedReason);

        Assert.Equal(4, artifact.Summary.ProjectCount);
        Assert.Equal(2, artifact.Summary.CheckedCount);
        Assert.Equal(2, artifact.Summary.NotCheckedCount);
        Assert.Equal(2, artifact.Summary.FindingCount);
        Assert.True(artifact.Passes.UnusedCode);
        Assert.False(artifact.Passes.Security);
        Assert.Equal(new[] { "CA1823", "CS0169", "CS0414", "IDE0051", "IDE0052" }, artifact.Rules.ToArray());
        Assert.Single(artifact.Analyzers);
        Assert.Single(artifact.Warnings);
    }

    [Fact]
    public async Task One_project_that_fails_is_not_checked_with_the_reason_and_the_others_carry_on()
    {
        var artifact = await Run(Mixed, new StandIn(throwFor: "src/Web/Web.csproj"));
        var web = artifact.Projects.Single(p => p.Path == "src/Web/Web.csproj");

        Assert.Equal(ProjectStatuses.NotChecked, web.Status);
        Assert.Equal("analysis failed: InvalidOperationException: boom", web.NotCheckedReason);
        Assert.Equal(ProjectStatuses.Checked, artifact.Projects.Single(p => p.Path == "src/Legacy/Legacy.vbproj").Status);
    }

    [Fact]
    public async Task Turned_off_runs_no_pass_and_says_so_on_every_project()
    {
        var analyser = new StandIn();
        var artifact = await Run(Mixed, analyser, enabled: false);

        Assert.Empty(analyser.Seen);
        Assert.False(artifact.Passes.UnusedCode);
        Assert.Empty(artifact.Rules);
        Assert.All(artifact.Projects, p => Assert.Equal(CodeAnalysisPipeline.DisabledReason, p.NotCheckedReason));
        Assert.StartsWith("turned off", CodeAnalysisCli.Describe(artifact));
    }

    [Fact]
    public async Task An_empty_repository_gives_an_empty_valid_artifact()
    {
        var artifact = await Run(Inventory(), new StandIn());

        Assert.Empty(artifact.Projects);
        Assert.Equal(0, artifact.Summary.ProjectCount);
        Assert.Empty(CodeAnalysisCli.Problems(artifact));
    }

    [Fact]
    public async Task The_artifact_conforms_to_its_schema_and_is_written_deterministically()
    {
        var artifact = await Run(Mixed, new StandIn());
        Assert.Empty(CodeAnalysisCli.Problems(artifact));

        var first = await File.ReadAllBytesAsync(await CodeAnalysisCli.WriteArtifactAsync(artifact, Path.Combine(_out, "a")));
        var second = await File.ReadAllBytesAsync(await CodeAnalysisCli.WriteArtifactAsync(await Run(Mixed, new StandIn()), Path.Combine(_out, "b")));
        Assert.Equal(first, second);
        Assert.False(first.Length >= 3 && first[0] == 0xEF && first[1] == 0xBB && first[2] == 0xBF, "written without a byte order mark");

        var path = Path.Combine(_out, "a", CodeAnalysisCli.OutputFileName);
        Assert.Equal("1.2.0", ArtifactUri.DeclaredVersion(path));
        using var document = JsonDocument.Parse(first);
        Assert.Equal("unused-code-and-vulnerability-analysis", document.RootElement.GetProperty("artifactType").GetString());
        Assert.Equal(25, document.RootElement.GetProperty("limits").GetProperty("fileSeconds").GetInt32());
    }

    [Fact]
    public async Task The_schema_refuses_a_not_checked_project_without_a_reason_and_a_reason_on_a_checked_one()
    {
        var artifact = await Run(Mixed, new StandIn());
        var project = artifact.Projects.Single(p => p.Status == ProjectStatuses.NotChecked && p.Path.EndsWith(".fsproj"));

        Assert.NotEmpty(CodeAnalysisCli.Problems(artifact with { Projects = [project with { NotCheckedReason = null }] }));
        Assert.NotEmpty(CodeAnalysisCli.Problems(artifact with { Projects = [project with { Status = ProjectStatuses.Checked }] }));
        Assert.Empty(CodeAnalysisCli.Problems(artifact with { Projects = [project with { Status = ProjectStatuses.Checked, NotCheckedReason = null }] }));
    }

    [Fact]
    public async Task The_schema_accepts_a_dropped_finding_and_timed_out_files()
    {
        var artifact = await Run(Mixed, new StandIn());
        var project = artifact.Projects.Single(p => p.Path == "src/Web/Web.csproj") with
        {
            Status = ProjectStatuses.CheckedWithErrors,
            CompileErrorCount = 2,
            Dropped =
            [
                new DroppedFinding
                {
                    RuleId = "IDE0051", Path = "src/Web/Default.aspx.cs", Line = 30, Member = "Default.Button1_Click(object, EventArgs)",
                    Reason = DropReasons.FalseAlarm, Detail = "named in Default.aspx markup (OnClick)",
                },
            ],
            TimedOutFiles = ["src/Web/Huge.cs"],
        };
        var changed = artifact with { Projects = [project], Summary = CodeAnalysisPipeline.Summarise([project]) };

        Assert.Empty(CodeAnalysisCli.Problems(changed));
        Assert.Equal(1, changed.Summary.FindingCount);
        Assert.Equal(1, changed.Summary.DroppedCount);
        Assert.Equal(1, changed.Summary.TimedOutFileCount);
        Assert.Equal(1, changed.Summary.CheckedWithErrorsCount);
    }

    [Fact]
    public async Task Signals_are_one_row_per_member_per_file_for_checked_projects_only()
    {
        var artifact = await Run(Mixed, new StandIn());
        var web = artifact.Projects.Single(p => p.Path == "src/Web/Web.csproj");
        var twice = web with
        {
            Findings =
            [
                .. web.Findings,
                web.Findings[0] with { Line = 9 },
                web.Findings[0] with { Member = "Sample.Orders.Other()", Line = 12 },
                web.Findings[0] with { Member = "Sample.Orders.ShouldSerializeColour()", Line = 20, Signal = FalseAlarmFilter.SerializationMethodSignal },
            ],
        };
        var changed = artifact with { Projects = [.. artifact.Projects.Where(p => p.Path != web.Path), twice] };

        var rows = CodeAnalysisSignals.From(changed);

        var webRows = rows.Where(r => r.ProjectId == web.ProjectId).Select(r => r.Signal).ToList();
        Assert.Equal(3, webRows.Count);
        var recalculate = webRows.Single(s => s.Value == "Sample.Orders.Recalculate()");
        Assert.Equal(UnusedCodeRules.Signal, recalculate.Name);
        Assert.Equal(2, recalculate.OccurrenceCount);
        Assert.Equal(new int?[] { 3, 9 }, recalculate.Evidence.Select(e => e.LineStart).ToArray());
        Assert.Equal("src/Web/Web.cs", recalculate.SourcePath);
        Assert.Equal(SignalTypes.Diagnostic, recalculate.Type);
        Assert.Equal(CodeAnalysisSignals.Extractor, recalculate.Extractor);
        Assert.Single(webRows, s => s.Name == FalseAlarmFilter.SerializationMethodSignal);
        // The not-checked projects (F#, the one that failed to parse) emit nothing.
        Assert.All(rows, r => Assert.Contains(r.ProjectId, artifact.Projects.Where(p => p.Status != ProjectStatuses.NotChecked).Select(p => p.ProjectId!.Value)));
    }

    [Fact]
    public async Task Standalone_mode_without_its_required_arguments_explains_them()
    {
        var error = new StringWriter();
        var code = await CodeAnalysisCli.RunAsync(["--repo", "."], TextReader.Null, TextWriter.Null, error);

        Assert.Equal(2, code);
        Assert.Contains("--inventory", error.ToString());
    }
}
