using Fingerprinting.Analysis;
using Fingerprinting.UnusedCodeAndVulnerabilityAnalysis;
using Fingerprinting.UnusedCodeAndVulnerabilityAnalysis.Cli;
using Fingerprinting.Domain;
using Fingerprinting.StepHost;
using Microsoft.Build.Locator;
using Xunit;

namespace Fingerprinting.Tests;

/// <summary>unused-code-and-vulnerability-analysis end to end on a real build of two small projects, one C# and one VB.NET (38-UNUSED-CODE-AND-VULNERABILITY-ANALYSIS.md
/// Parts B and C): a scratch copy, restore (offline: net10.0 without packages), MSBuildWorkspace and the .NET SDK's own
/// analyzers. Needs the dotnet SDK, as building these tests does.</summary>
public sealed class CodeAnalysisRoslynTests : IDisposable
{
    private readonly string _root = Path.Combine(Path.GetTempPath(), "code-analysis-roslyn-" + Guid.NewGuid().ToString("N"));

    // Roslyn's MSBuildWorkspace needs MSBuild's own assemblies in this process. The step registers them first thing
    // (Program.cs, StepBootstrap.Initialise); the test process does the same before any test of this class runs.
    static CodeAnalysisRoslynTests()
    {
        if (!MSBuildLocator.IsRegistered) MSBuildLocator.RegisterDefaults();
    }

    public CodeAnalysisRoslynTests()
    {
        Write("src/Cs/Cs.csproj", """
            <Project Sdk="Microsoft.NET.Sdk">
              <PropertyGroup>
                <TargetFramework>net10.0</TargetFramework>
                <ImplicitUsings>disable</ImplicitUsings>
                <Nullable>disable</Nullable>
                <!-- Set aside by the analysis: every repository is measured alike. -->
                <NoWarn>CS0169;CS0414</NoWarn>
                <TreatWarningsAsErrors>true</TreatWarningsAsErrors>
              </PropertyGroup>
            </Project>
            """);
        Write("src/Cs/Orders.cs", """
            namespace Sample
            {
                public class Orders
                {
                    private int _neverUsed;
                    private int _assignedOnly;

                    public void Place() { _assignedOnly = 1; Used(); }

                    private void Recalculate() { }

                    private void Used() { }
                }
            }
            """);
        Write("src/Vb/Vb.vbproj", """
            <Project Sdk="Microsoft.NET.Sdk">
              <PropertyGroup>
                <TargetFramework>net10.0</TargetFramework>
                <RootNamespace>Sample</RootNamespace>
              </PropertyGroup>
            </Project>
            """);
        Write("src/Vb/Invoices.vb", """
            Public Class Invoices
                Private _neverUsed As Integer

                Public Sub Send()
                    Used()
                End Sub

                Private Sub Recalculate()
                End Sub

                Private Sub Used()
                End Sub
            End Class
            """);
        Write("src/Broken/Broken.csproj", """
            <Project Sdk="Microsoft.NET.Sdk">
              <PropertyGroup>
                <TargetFramework>net10.0</TargetFramework>
              </PropertyGroup>
            </Project>
            """);
        Write("src/Broken/Broken.cs", """
            namespace Sample
            {
                public class Broken
                {
                    private int _neverUsed;
                    public MissingType Value { get; set; }
                }
            }
            """);
        WriteFilterFixture();
        WritePublicFixture();
    }

    /// <summary>One project with a finding for each false-alarm rule of Part D, and one real one.</summary>
    /// <summary>Part N and O: a library whose public code is partly used. Entry carries an attribute, so it and its
    /// members are never candidates; it uses Orders, Orders.Total (which uses Tax) and Report.</summary>
    private void WritePublicFixture()
    {
        Write("src/Pub/Pub.csproj", """
            <Project Sdk="Microsoft.NET.Sdk">
              <PropertyGroup>
                <TargetFramework>net10.0</TargetFramework>
                <OutputType>Library</OutputType>
                <ImplicitUsings>disable</ImplicitUsings>
                <Nullable>disable</Nullable>
              </PropertyGroup>
            </Project>
            """);
        Write("src/Pub/Shop.cs", """
            using System;

            namespace Shop
            {
                // Calls into the rest, so they are used.
                [Serializable]
                public class Entry
                {
                    public void Run() { new Orders().Total(); new Report(); }
                }

                public class Orders
                {
                    public int Total() { return Tax() + 1; }
                    public int Tax() { return 2; }
                    public void NeverCalled() { }
                }

                public class Report
                {
                    public string Print() { return "r"; }
                }

                public class Ghost
                {
                    public void Haunt()
                    {
                    }
                }

                public class Circle
                {
                    public Circle Next() { return new Circle(); }
                }
            }
            """);
    }

    private void WriteFilterFixture()
    {
        Write("src/Sec/Sec.csproj", """
            <Project Sdk="Microsoft.NET.Sdk">
              <PropertyGroup>
                <TargetFramework>net10.0</TargetFramework>
                <ImplicitUsings>disable</ImplicitUsings>
                <Nullable>disable</Nullable>
              </PropertyGroup>
            </Project>
            """);
        Write("src/Sec/Queries.cs", """
            using System;
            using System.Data.Common;

            namespace Sample
            {
                public class Queries
                {
                    public int Delete(DbConnection connection, string id)
                    {
                        using (var command = connection.CreateCommand())
                        {
                            command.CommandText = "DELETE FROM Orders WHERE Id = '" + id + "'";
                            return command.ExecuteNonQuery();
                        }
                    }

                    public int Pick() { return new Random().Next(10); }

                    private int _spare;
                }
            }
            """);
        Write("src/Filters/Filters.csproj", """
            <Project Sdk="Microsoft.NET.Sdk">
              <PropertyGroup>
                <TargetFramework>net10.0</TargetFramework>
                <ImplicitUsings>disable</ImplicitUsings>
                <Nullable>disable</Nullable>
              </PropertyGroup>
            </Project>
            """);
        Write("src/Filters/Default.aspx", """
            <%@ Page Language="C#" CodeBehind="DefaultPage.cs" Inherits="Sample.DefaultPage" %>
            <asp:Button ID="Save" runat="server" OnClick="SaveClicked" />
            <ctl:Stars ID="Rating" runat="server" Direction="LeftToRight" />
            """);
        Write("src/Filters/DefaultPage.cs", """
            namespace Sample
            {
                public partial class DefaultPage
                {
                    private void SaveClicked() { }
                }
            }
            """);
        Write("src/Filters/Settings.Designer.cs", """
            namespace Sample
            {
                public partial class Settings
                {
                    private int _designerLeftover;
                }
            }
            """);
        Write("src/Filters/Proxy.cs", """
            // <auto-generated />
            namespace Sample
            {
                public class Proxy
                {
                    private int _proxyField;
                }
            }
            """);
        Write("src/Filters/Widget.cs", """
            using System.Reflection;
            using System.Runtime.Serialization;

            namespace Sample
            {
                public class Widget
                {
                    public string Title { get; set; }

                    private bool ShouldSerializeTitle() { return Title != null; }

                    private void ResetTitle() { Title = null; }

                    private bool ShouldSerializeColour() { return true; }

                    [DataMember]
                    private string _payload;

                    private void ByName() { }

                    private void Direction() { }

                    private void ReallyUnused() { }

                    public object Find() { return GetType().GetMethod("ByName", BindingFlags.NonPublic | BindingFlags.Instance); }

                    public string ActionName() { return "Direction"; }
                }
            }
            """);
    }

    public void Dispose()
    {
        foreach (var folder in new[] { _root })
        {
            try
            {
                if (Directory.Exists(folder)) Directory.Delete(folder, recursive: true);
            }
            catch (IOException)
            {
                // A build host may still hold a file for a moment; temp is cleaned eventually.
            }
        }
    }

    private void Write(string relative, string text)
    {
        var path = Path.Combine(_root, relative.Replace('/', Path.DirectorySeparatorChar));
        Directory.CreateDirectory(Path.GetDirectoryName(path)!);
        File.WriteAllText(path, text);
    }

    private static InventoryProject Project(string path, string type) => new() { RelativePath = path, StructuralType = type, ParseStatus = "success" };

    [Fact]
    public async Task Finds_unused_private_members_in_csharp_and_vb_and_counts_compile_errors()
    {
        var inventory = new SolutionProjectInventory
        {
            RepositoryId = Guid.Parse("11111111-2222-3333-4444-555555555555"),
            RepositorySlug = "fixture",
            Projects =
            [
                Project("src/Cs/Cs.csproj", "csharp_project"),
                Project("src/Vb/Vb.vbproj", "vb_project"),
                Project("src/Broken/Broken.csproj", "csharp_project"),
                Project("src/Missing/Missing.csproj", "csharp_project"),
            ],
        };
        var sdk = MSBuildLocator.QueryVisualStudioInstances().FirstOrDefault()?.MSBuildPath;
        // The scratch copy goes where the step puts it (ScratchRepository.DefaultParent), not under %TEMP%, which can
        // be an 8.3 short path that would not match the paths MSBuild reports.
        var environment = new AnalysisEnvironment(sdk);
        var options = new CodeAnalysisOptions(true, false, TimeSpan.FromSeconds(60), TimeSpan.FromSeconds(300));

        var artifact = await CodeAnalysisCli.BuildAsync(_root, inventory, path => StandaloneIds.ProjectId(inventory.RepositoryId, path), options,
            environment, StepProgress.Silent(), CancellationToken.None);
        var byPath = artifact.Projects.ToDictionary(p => p.Path);
        string Describe(AnalysedProject p) => $"{p.Path}: {p.Status} {p.NotCheckedReason} [{string.Join("; ", p.Findings.Select(f => $"{f.RuleId} {f.Member}"))}]"
                                             + $" warnings: {string.Join("; ", artifact.Warnings.Select(w => w.Message))}";

        var cs = byPath["src/Cs/Cs.csproj"];
        Assert.True(cs.Status == ProjectStatuses.Checked, Describe(cs));
        Assert.Equal(0, cs.CompileErrorCount);
        var csMembers = cs.Findings.Select(f => f.Member ?? "").ToList();
        Assert.True(csMembers.Count == 3, Describe(cs));
        Assert.Contains(csMembers, m => m.EndsWith("_neverUsed", StringComparison.Ordinal));
        Assert.Contains(csMembers, m => m.EndsWith("_assignedOnly", StringComparison.Ordinal));
        Assert.Contains(csMembers, m => m.Contains("Recalculate", StringComparison.Ordinal));
        Assert.DoesNotContain(csMembers, m => m.Contains("Used()", StringComparison.Ordinal));
        Assert.All(cs.Findings, f =>
        {
            Assert.Equal("src/Cs/Orders.cs", f.Path);
            Assert.Equal(UnusedCodeRules.Signal, f.Signal);
            Assert.True(UnusedCodeRules.Contains(f.RuleId));
        });
        Assert.Equal("IDE0051", cs.Findings.Single(f => f.Member!.Contains("Recalculate", StringComparison.Ordinal)).RuleId);

        var vb = byPath["src/Vb/Vb.vbproj"];
        Assert.True(vb.Status == ProjectStatuses.Checked, Describe(vb));
        // One naming format for both languages: no modifiers, no declaration syntax. Ordinal order: "R" sorts before "_".
        Assert.Equal(new[] { "Sample.Invoices.Recalculate()", "Sample.Invoices._neverUsed" },
            vb.Findings.Select(f => f.Member ?? "").Order(StringComparer.Ordinal).ToArray());
        Assert.Equal(new[] { "Sample.Orders.Recalculate()", "Sample.Orders._assignedOnly", "Sample.Orders._neverUsed" },
            csMembers.Order(StringComparer.Ordinal).ToArray());

        var broken = byPath["src/Broken/Broken.csproj"];
        Assert.True(broken.Status == ProjectStatuses.CheckedWithErrors, Describe(broken));
        Assert.True(broken.CompileErrorCount >= 1);
        var firstError = broken.CompileErrors[0];
        Assert.Equal("CS0246", firstError.Id);
        Assert.Contains("MissingType", firstError.Example);
        Assert.EndsWith("(src/Broken/Broken.cs:6)", firstError.Example);
        Assert.Empty(cs.CompileErrors);
        Assert.Contains(broken.Findings, f => f.Member!.EndsWith("_neverUsed", StringComparison.Ordinal));

        var missing = byPath["src/Missing/Missing.csproj"];
        Assert.Equal(ProjectStatuses.NotChecked, missing.Status);
        Assert.Equal("the project file is not in the repository", missing.NotCheckedReason);

        Assert.NotEmpty(artifact.Analyzers);
        Assert.Empty(CodeAnalysisCli.Problems(artifact));
        Assert.False(Directory.Exists(Path.Combine(_root, "src", "Cs", "obj")), "the repository is never written to");
    }

    [Fact]
    public async Task The_security_pass_reports_microsofts_security_rules_as_signals_beside_the_unused_code_findings()
    {
        var inventory = new SolutionProjectInventory
        {
            RepositoryId = Guid.Parse("11111111-2222-3333-4444-555555555555"),
            RepositorySlug = "fixture",
            Projects = [Project("src/Sec/Sec.csproj", "csharp_project")],
        };
        var sdk = MSBuildLocator.QueryVisualStudioInstances().FirstOrDefault()?.MSBuildPath;
        async Task<CodeAnalysisArtifact> Run(bool security) => await CodeAnalysisCli.BuildAsync(_root, inventory,
            path => StandaloneIds.ProjectId(inventory.RepositoryId, path),
            new CodeAnalysisOptions(true, security, TimeSpan.FromSeconds(60), TimeSpan.FromSeconds(300)),
            new AnalysisEnvironment(sdk), StepProgress.Silent(), CancellationToken.None);

        var artifact = await Run(security: true);
        var project = Assert.Single(artifact.Projects);
        var described = $"{project.Status} {project.NotCheckedReason} security: {project.SecurityNotCheckedReason} "
                        + $"[{string.Join("; ", project.Findings.Select(f => $"{f.Pass} {f.RuleId} {f.Signal} {f.Line} {f.Member}"))}]"
                        + $" warnings: {string.Join("; ", artifact.Warnings.Select(w => w.Message))}";
        Assert.True(project.Status == ProjectStatuses.Checked, described);
        Assert.True(project.SecurityNotCheckedReason is null, described);
        Assert.True(artifact.Passes.Security);
        Assert.Contains("CA2100", artifact.Rules);
        Assert.Contains("CA5394", artifact.Rules);

        var security = project.Findings.Where(f => f.Pass == AnalysisPasses.Security).ToList();
        var sql = Assert.Single(security, f => f.Signal == "SQL_INJECTION");
        Assert.Equal("CA2100", sql.RuleId);
        Assert.Equal("src/Sec/Queries.cs", sql.Path);
        Assert.Equal(12, sql.Line);
        Assert.Equal("Sample.Queries.Delete(System.Data.Common.DbConnection, string)", sql.Member);
        Assert.Equal(WarningSeverities.Warning, sql.Severity);
        var random = Assert.Single(security, f => f.Signal == "WEAK_RANDOM");
        Assert.Equal("CA5394", random.RuleId);
        Assert.Equal(17, random.Line);
        Assert.True(security.Count == 2, described);
        Assert.Equal(2, artifact.Summary.SecurityFindingCount);
        Assert.Equal(0, artifact.Summary.SecurityNotCheckedCount);

        // The unused-code pass is unchanged by the second pass.
        var unused = Assert.Single(project.Findings, f => f.Pass == AnalysisPasses.UnusedCode);
        Assert.Equal("Sample.Queries._spare", unused.Member);
        Assert.Equal(3, artifact.Summary.FindingCount);
        Assert.Empty(CodeAnalysisCli.Problems(artifact));

        var signals = CodeAnalysisSignals.From(artifact).Select(s => s.Signal.Name).Order(StringComparer.Ordinal).ToArray();
        Assert.Equal(new[] { "SQL_INJECTION", UnusedCodeRules.Signal, "WEAK_RANDOM" }, signals);

        // Off, the security rules do not run at all.
        var off = await Run(security: false);
        var offProject = Assert.Single(off.Projects);
        Assert.False(off.Passes.Security);
        Assert.DoesNotContain("CA2100", off.Rules);
        Assert.All(offProject.Findings, f => Assert.Equal(AnalysisPasses.UnusedCode, f.Pass));
        Assert.Null(offProject.SecurityNotCheckedReason);
        Assert.Equal(0, off.Summary.SecurityFindingCount);
    }

    [Fact]
    public async Task Drops_false_alarms_with_their_reason_and_keeps_real_findings()
    {
        var inventory = new SolutionProjectInventory
        {
            RepositoryId = Guid.Parse("11111111-2222-3333-4444-555555555555"),
            RepositorySlug = "fixture",
            Projects = [Project("src/Filters/Filters.csproj", "csharp_project")],
        };
        var sdk = MSBuildLocator.QueryVisualStudioInstances().FirstOrDefault()?.MSBuildPath;
        var options = new CodeAnalysisOptions(true, false, TimeSpan.FromSeconds(60), TimeSpan.FromSeconds(300));

        var artifact = await CodeAnalysisCli.BuildAsync(_root, inventory, path => StandaloneIds.ProjectId(inventory.RepositoryId, path), options,
            new AnalysisEnvironment(sdk), StepProgress.Silent(), CancellationToken.None);
        var project = Assert.Single(artifact.Projects);
        var described = $"{project.Status} {project.NotCheckedReason} kept: [{string.Join("; ", project.Findings.Select(f => $"{f.RuleId} {f.Member} {f.Signal}"))}]"
                        + $" dropped: [{string.Join("; ", project.Dropped.Select(d => $"{d.RuleId} {d.Member} {d.Detail}"))}]";
        Assert.True(project.Status == ProjectStatuses.Checked, described);

        string? Dropped(string member) => project.Dropped.FirstOrDefault(d => d.Member is { } m && m.Contains(member, StringComparison.Ordinal))?.Detail;
        bool Kept(string member) => project.Findings.Any(f => f.Member is { } m && m.Contains(member, StringComparison.Ordinal));

        Assert.True(Kept("ReallyUnused"), described);
        Assert.Equal("Used by name in src/Filters/Default.aspx, markup or configuration the compiler does not see. Not unused", Dropped("SaveClicked"));
        Assert.Equal("Generated by a designer or tool (Settings.Designer.cs), not written by hand. Not counted; fix it in the designer", Dropped("_designerLeftover"));
        Assert.Equal("Generated code (Proxy.cs has an <auto-generated> header), not written by hand. Not counted", Dropped("_proxyField"));
        Assert.Equal("Read by a serializer or framework ([DataMember]), which the compiler does not see. Not unused", Dropped("_payload"));
        Assert.StartsWith("Its name appears as a string in the code (\"ByName\")", Dropped("ByName"));
        // In the code as a string and, by coincidence, as an attribute in markup: the string is the reason given.
        Assert.StartsWith("Its name appears as a string in the code (\"Direction\")", Dropped("Direction"));
        Assert.All(project.Dropped, d => Assert.Equal(DropReasons.FalseAlarm, d.Reason));

        // The designer's own convention is never reported; a ShouldSerialize with no property, when the analyzer
        // reports it, is kept as a bug of its own.
        Assert.False(Kept("ShouldSerializeTitle"), described);
        Assert.False(Kept("ResetTitle"), described);
        foreach (var colour in project.Findings.Where(f => f.Member!.Contains("ShouldSerializeColour", StringComparison.Ordinal)))
        {
            Assert.Equal(FalseAlarmFilter.SerializationMethodSignal, colour.Signal);
        }

        Assert.Equal(project.Dropped.Count, artifact.Summary.DroppedCount);
        Assert.Empty(CodeAnalysisCli.Problems(artifact));
    }

    [Fact]
    public async Task Reports_public_code_with_no_reference_in_the_solution_and_the_size_of_the_unused_code()
    {
        var inventory = new SolutionProjectInventory
        {
            RepositoryId = Guid.Parse("11111111-2222-3333-4444-555555555555"),
            RepositorySlug = "fixture",
            Projects = [Project("src/Pub/Pub.csproj", "csharp_project") with { OutputType = "Library" }],
        };
        var sdk = MSBuildLocator.QueryVisualStudioInstances().FirstOrDefault()?.MSBuildPath;
        async Task<CodeAnalysisArtifact> Run(bool unreferencedPublic) => await CodeAnalysisCli.BuildAsync(_root, inventory,
            path => StandaloneIds.ProjectId(inventory.RepositoryId, path),
            new CodeAnalysisOptions(true, false, TimeSpan.FromSeconds(60), TimeSpan.FromSeconds(300)) { Public = unreferencedPublic },
            new AnalysisEnvironment(sdk), StepProgress.Silent(), CancellationToken.None);

        var artifact = await Run(unreferencedPublic: true);
        var project = Assert.Single(artifact.Projects);
        var described = $"{project.Status} {project.NotCheckedReason} public: {project.PublicNotCheckedReason} "
                        + $"[{string.Join("; ", project.Findings.Select(f => $"{f.RuleId} {f.Member} {f.Line}-{f.EndLine}"))}]"
                        + $" dropped: [{string.Join("; ", project.Dropped.Select(d => $"{d.RuleId} {d.Member} {d.Detail}"))}]";
        Assert.True(project.Status == ProjectStatuses.Checked, described);
        Assert.True(project.PublicNotCheckedReason is null, described);
        Assert.True(artifact.Passes.UnreferencedPublic);
        Assert.Contains("MPU001", artifact.Rules);

        // Methods nothing calls; a type nothing uses, alone (not its members), including one only its own code uses.
        var found = project.Findings.Select(f => $"{f.RuleId} {f.Member}").Order(StringComparer.Ordinal).ToList();
        Assert.Equal(
            ["MPU001 Shop.Orders.NeverCalled()", "MPU001 Shop.Report.Print()", "MPU002 Shop.Circle", "MPU002 Shop.Ghost"],
            found);
        Assert.All(project.Findings, f =>
        {
            Assert.Equal(UnreferencedPublicRules.Signal, f.Signal);
            Assert.Equal(AnalysisPasses.UnusedCode, f.Pass);
            Assert.True(f.Library, described);
            Assert.Contains("in a library", f.Message, StringComparison.Ordinal);
        });
        var ghost = Assert.Single(project.Findings, f => f.Member == "Shop.Ghost");
        Assert.Equal("src/Pub/Shop.cs", ghost.Path);
        Assert.Equal(24, ghost.Line);
        Assert.Equal(29, ghost.EndLine);
        Assert.Equal(16, Assert.Single(project.Findings, f => f.Member == "Shop.Orders.NeverCalled()").EndLine);

        // Part O: 35 lines, 5 blank and 1 comment-only; unused: NeverCalled 1, Print 1, Ghost 6, Circle 4.
        Assert.Equal(1, project.CodeFileCount);
        Assert.Equal(29, project.CodeLineCount);
        Assert.Equal(12, project.UnusedLineCount);
        Assert.Equal(12, project.UnreferencedPublicLineCount);
        var file = Assert.Single(project.Files);
        Assert.Equal(("src/Pub/Shop.cs", 29, 12), (file.Path, file.CodeLines, file.UnusedLines));
        Assert.Equal((4, 1, 29, 12, 1), (artifact.Summary.UnreferencedPublicCount, artifact.Summary.CodeFileCount,
            artifact.Summary.CodeLineCount, artifact.Summary.UnusedLineCount, artifact.Summary.FilesWithUnusedCount));

        // Its signals are ambiguous: item-detection shows them as possible, not as work.
        var signals = CodeAnalysisSignals.From(artifact);
        Assert.All(signals, s => Assert.All(s.Signal.Evidence, e => Assert.Equal("ambiguous", e.Certainty)));
        Assert.Contains(signals, s => s.Signal.Value == "Shop.Ghost" && s.Signal.Evidence.Single().LineEnd == 29);
        Assert.Empty(CodeAnalysisCli.Problems(artifact));

        var off = await Run(unreferencedPublic: false);
        var offProject = Assert.Single(off.Projects);
        Assert.False(off.Passes.UnreferencedPublic);
        Assert.DoesNotContain("MPU001", off.Rules);
        Assert.Empty(offProject.Findings);
        Assert.Equal((29, 0), (offProject.CodeLineCount, offProject.UnusedLineCount));
    }

    /// <summary>Part N (2026-11-30): what a test runner or a web host calls by itself is not unused. A test class (its
    /// own [Fact], or one inherited), every member of it, and the startup methods the host calls by name. The test
    /// framework's attribute and the host's interfaces are declared here, in their real namespaces, so no package is
    /// needed.</summary>
    [Fact]
    public async Task Test_classes_and_startup_methods_are_not_reported_as_public_code_with_no_reference()
    {
        Write("src/Conv/Conv.csproj", """
            <Project Sdk="Microsoft.NET.Sdk">
              <PropertyGroup>
                <TargetFramework>net10.0</TargetFramework>
                <OutputType>Library</OutputType>
                <ImplicitUsings>disable</ImplicitUsings>
                <Nullable>disable</Nullable>
              </PropertyGroup>
            </Project>
            """);
        Write("src/Conv/Hosts.cs", """
            namespace Xunit
            {
                [System.AttributeUsage(System.AttributeTargets.Method)]
                public class FactAttribute : System.Attribute { }
            }

            namespace Microsoft.Extensions.DependencyInjection
            {
                public interface IServiceCollection { }
            }

            namespace Microsoft.AspNetCore.Builder
            {
                public interface IApplicationBuilder { }
            }
            """);
        Write("src/Conv/Conv.cs", """
            using System;
            using Microsoft.AspNetCore.Builder;
            using Microsoft.Extensions.DependencyInjection;
            using Xunit;

            namespace Conv
            {
                [Serializable]
                public class Boot
                {
                    public void Run() { new Startup(); }
                }

                public class Startup
                {
                    public void ConfigureServices(IServiceCollection services) { }
                    public void Configure(IApplicationBuilder app) { }
                    public void ConfigureDevelopment(IApplicationBuilder app) { }
                    public void NeverCalled() { }
                }

                public class CartTests
                {
                    [Fact]
                    public void Adds_an_item() { }

                    public void Helper() { }
                }

                public class BaseTests
                {
                    [Fact]
                    public void Runs() { }
                }

                public class DerivedTests : BaseTests
                {
                    public void Extra() { }
                }
            }
            """);
        var inventory = new SolutionProjectInventory
        {
            RepositoryId = Guid.Parse("11111111-2222-3333-4444-555555555555"),
            RepositorySlug = "fixture",
            Projects = [Project("src/Conv/Conv.csproj", "csharp_project") with { OutputType = "Library" }],
        };
        var sdk = MSBuildLocator.QueryVisualStudioInstances().FirstOrDefault()?.MSBuildPath;
        var artifact = await CodeAnalysisCli.BuildAsync(_root, inventory,
            path => StandaloneIds.ProjectId(inventory.RepositoryId, path),
            new CodeAnalysisOptions(true, false, TimeSpan.FromSeconds(60), TimeSpan.FromSeconds(300)) { Public = true },
            new AnalysisEnvironment(sdk), StepProgress.Silent(), CancellationToken.None);

        var project = Assert.Single(artifact.Projects);
        var found = project.Findings.Where(f => f.Signal == UnreferencedPublicRules.Signal)
            .Select(f => $"{f.RuleId} {f.Member}").Order(StringComparer.Ordinal).ToList();
        Assert.True(project.Status == ProjectStatuses.Checked, $"{project.Status} {project.NotCheckedReason} [{string.Join("; ", found)}]");
        Assert.Equal(["MPU001 Conv.Startup.NeverCalled()"], found);
    }

    /// <summary>Parts C and N (2026-12-14): a library and a test project that references it and xUnit. What only the
    /// test project uses is used: a public method, a public type, an internal method through InternalsVisibleTo, and a
    /// private method it invokes by reflection. What nothing uses is still reported. When <paramref name="restorable"/>
    /// is false the test project cannot be restored (its test framework's version is not on this machine and its
    /// NuGet.config lists no source), so it is not checked and its code counts by name.</summary>
    private void WriteTestUseFixture(bool restorable)
    {
        Write("src/Ledger/Ledger.csproj", """
            <Project Sdk="Microsoft.NET.Sdk">
              <PropertyGroup>
                <TargetFramework>net10.0</TargetFramework>
                <OutputType>Library</OutputType>
                <ImplicitUsings>disable</ImplicitUsings>
                <Nullable>disable</Nullable>
              </PropertyGroup>
            </Project>
            """);
        Write("src/Ledger/Book.cs", """
            [assembly: System.Runtime.CompilerServices.InternalsVisibleTo("Ledger.Tests")]

            namespace Ledger
            {
                public class Book
                {
                    // Called only by the test project.
                    public int Balance() { return 0; }

                    // Called by nothing.
                    public void Close() { }

                    // Called only by the test project, through InternalsVisibleTo.
                    internal int Entries() { return 0; }

                    // Invoked only by the test project, by reflection.
                    private void Reconcile() { }

                    // Used by nothing.
                    private void Rebuild() { }
                }

                // Used only by the test project.
                public static class Rounding
                {
                    public static decimal ToCents(decimal value) { return value; }
                }

                // Used by nothing.
                public class Archive
                {
                    public void Store() { }
                }
            }
            """);
        Write("tests/Ledger.Tests/Ledger.Tests.csproj", $"""
            <Project Sdk="Microsoft.NET.Sdk">
              <PropertyGroup>
                <TargetFramework>net10.0</TargetFramework>
                <ImplicitUsings>disable</ImplicitUsings>
                <Nullable>disable</Nullable>
                <IsTestProject>true</IsTestProject>
              </PropertyGroup>
              <ItemGroup>
                <PackageReference Include="xunit" Version="{(restorable ? "2.9.2" : "99.0.0")}" />
              </ItemGroup>
              <ItemGroup>
                <ProjectReference Include="..\..\src\Ledger\Ledger.csproj" />
              </ItemGroup>
            </Project>
            """);
        if (!restorable)
        {
            Write("tests/Ledger.Tests/NuGet.config", """
                <?xml version="1.0" encoding="utf-8"?>
                <configuration>
                  <packageSources>
                    <clear />
                  </packageSources>
                </configuration>
                """);
        }

        Write("tests/Ledger.Tests/BookTests.cs", """
            using System.Reflection;
            using Xunit;

            namespace Ledger.Tests
            {
                public class BookTests
                {
                    [Fact]
                    public void A_new_book_has_no_balance()
                    {
                        var book = new Book();
                        Assert.Equal(0, book.Balance());
                        Assert.Equal(0, book.Entries());
                        Assert.Equal(1.5m, Rounding.ToCents(1.5m));
                        typeof(Book).GetMethod("Reconcile", BindingFlags.Instance | BindingFlags.NonPublic).Invoke(book, null);
                    }
                }
            }
            """);
    }

    [Theory]
    [InlineData(true)]
    [InlineData(false)]
    public async Task Code_used_only_by_a_test_project_is_not_reported_as_unused(bool restorable)
    {
        WriteTestUseFixture(restorable);
        var inventory = new SolutionProjectInventory
        {
            RepositoryId = Guid.Parse("11111111-2222-3333-4444-555555555555"),
            RepositorySlug = "fixture",
            Projects =
            [
                Project("src/Ledger/Ledger.csproj", "csharp_project") with { OutputType = "Library" },
                Project("tests/Ledger.Tests/Ledger.Tests.csproj", "csharp_project"),
            ],
        };
        var sdk = MSBuildLocator.QueryVisualStudioInstances().FirstOrDefault()?.MSBuildPath;
        var artifact = await CodeAnalysisCli.BuildAsync(_root, inventory,
            path => StandaloneIds.ProjectId(inventory.RepositoryId, path),
            new CodeAnalysisOptions(true, false, TimeSpan.FromSeconds(60), TimeSpan.FromSeconds(300)) { Public = true },
            new AnalysisEnvironment(sdk), StepProgress.Silent(), CancellationToken.None);

        var byPath = artifact.Projects.ToDictionary(p => p.Path);
        var ledger = byPath["src/Ledger/Ledger.csproj"];
        var tests = byPath["tests/Ledger.Tests/Ledger.Tests.csproj"];
        var described = string.Join(" | ", artifact.Projects.Select(p =>
            $"{p.Path}: {p.Status} {p.NotCheckedReason} [{string.Join("; ", p.Findings.Select(f => $"{f.RuleId} {f.Member}"))}]"
            + $" dropped: [{string.Join("; ", p.Dropped.Select(d => $"{d.RuleId} {d.Member} {d.Detail}"))}]"));
        Assert.True(ledger.Status == ProjectStatuses.Checked, described);
        Assert.True(ledger.PublicNotCheckedReason is null, described);
        Assert.True(restorable ? tests.Status == ProjectStatuses.Checked : tests.Status == ProjectStatuses.NotChecked, described);

        // Only what nothing uses: Close() and Archive (public), Rebuild() (private).
        var found = ledger.Findings.Select(f => $"{f.RuleId} {f.Member}").Order(StringComparer.Ordinal).ToList();
        Assert.True(
            found.SequenceEqual(["IDE0051 Ledger.Book.Rebuild()", "MPU001 Ledger.Book.Close()", "MPU002 Ledger.Archive"]),
            described);

        // The private method the test project invokes by reflection is dropped, with where its name was found.
        var reconcile = Assert.Single(ledger.Dropped, d => d.Member == "Ledger.Book.Reconcile()");
        Assert.Equal(DropReasons.FalseAlarm, reconcile.Reason);
        Assert.Contains("tests/Ledger.Tests/Ledger.Tests.csproj", reconcile.Detail, StringComparison.Ordinal);
        Assert.Empty(CodeAnalysisCli.Problems(artifact));
    }
}
