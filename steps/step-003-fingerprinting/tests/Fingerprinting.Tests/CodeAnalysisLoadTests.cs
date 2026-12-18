using System.Text.Json;
using System.Text.RegularExpressions;
using Fingerprinting.Analysis;
using Fingerprinting.Domain;
using Fingerprinting.StepHost;
using Fingerprinting.UnusedCodeAndVulnerabilityAnalysis;
using Fingerprinting.UnusedCodeAndVulnerabilityAnalysis.Cli;
using Microsoft.Build.Locator;
using Xunit;

namespace Fingerprinting.Tests;

/// <summary>unused-code-and-vulnerability-analysis — every project loaded together, in one solution, with the same
/// results as loading each alone (38-UNUSED-CODE-AND-VULNERABILITY-ANALYSIS.md Part A, "Load").</summary>
public sealed class CodeAnalysisLoadTests : IDisposable
{
    private readonly string _root = Path.Combine(Path.GetTempPath(), "code-analysis-load-" + Guid.NewGuid().ToString("N"));
    private string Repo => Path.Combine(_root, "repo");

    static CodeAnalysisLoadTests()
    {
        if (!MSBuildLocator.IsRegistered) MSBuildLocator.RegisterDefaults();
    }

    public CodeAnalysisLoadTests()
    {
        Write("src/App/App.csproj", """
            <Project Sdk="Microsoft.NET.Sdk">
              <PropertyGroup><TargetFramework>net10.0</TargetFramework></PropertyGroup>
              <ItemGroup><ProjectReference Include="..\Lib\Lib.csproj" /></ItemGroup>
            </Project>
            """);
        Write("src/App/Program.cs", """
            namespace App
            {
                public static class Program
                {
                    private static int _neverUsed;
                    public static int Main() => Lib.Prices.Total(2);
                }
            }
            """);
        Write("src/Lib/Lib.csproj", """
            <Project Sdk="Microsoft.NET.Sdk">
              <PropertyGroup><TargetFramework>net10.0</TargetFramework></PropertyGroup>
            </Project>
            """);
        Write("src/Lib/Prices.cs", """
            namespace Lib
            {
                public static class Prices
                {
                    public static int Total(int count) => count * 3;
                }
            }
            """);
        // No SDK and no import: MSBuild fails both ("does not contain 'Compile' target"). Bare names a source file, so
        // it loads without its framework; Empty names none, so it does not load.
        Write("src/Empty/Empty.csproj", "<Project />");
        Write("src/Bare/Bare.csproj", """
            <Project>
              <ItemGroup><Compile Include="Bare.cs" /></ItemGroup>
            </Project>
            """);
        Write("src/Bare/Bare.cs", "namespace Bare { public class Thing { private int _unused; } }");
    }

    public void Dispose()
    {
        try
        {
            if (Directory.Exists(_root)) Directory.Delete(_root, recursive: true);
        }
        catch (IOException)
        {
            // A build host that has just stopped can hold a file for a moment.
        }
    }

    private void Write(string relative, string text)
    {
        var path = Path.Combine(Repo, relative.Replace('/', Path.DirectorySeparatorChar));
        Directory.CreateDirectory(Path.GetDirectoryName(path)!);
        File.WriteAllText(path, text);
    }

    private static InventoryProject Project(string path) => new() { RelativePath = path, StructuralType = "csharp_project", ParseStatus = "success" };

    private async Task<(CodeAnalysisArtifact Artifact, JsonDocument Profile)> RunAsync(params string[] projects)
    {
        var inventory = new SolutionProjectInventory
        {
            RepositoryId = Guid.Parse("11111111-2222-3333-4444-555555555555"),
            RepositorySlug = "fixture",
            Projects = [.. projects.Select(Project)],
        };
        var sdk = MSBuildLocator.QueryVisualStudioInstances().FirstOrDefault()?.MSBuildPath;
        var options = new CodeAnalysisOptions(true, false, TimeSpan.FromSeconds(60), TimeSpan.FromSeconds(300));
        var output = Path.Combine(_root, "out-" + Guid.NewGuid().ToString("N"));
        Directory.CreateDirectory(output);
        CodeAnalysisArtifact artifact;
        using (var progress = new StepProgress(output, TextWriter.Null))
        {
            artifact = await CodeAnalysisCli.BuildAsync(Repo, inventory, path => StandaloneIds.ProjectId(inventory.RepositoryId, path), options,
                new AnalysisEnvironment(sdk), progress, CancellationToken.None);
            progress.Finish();
        }

        return (artifact, JsonDocument.Parse(File.ReadAllText(Path.Combine(output, "timing-profile.json"))));
    }

    /// <summary>The scratch folder's own name differs from run to run.</summary>
    private static string WithoutScratch(string? reason) =>
        Regex.Replace(reason ?? "", @"code-analysis-scratch\\[0-9a-f]{32}\\", @"code-analysis-scratch\…\");

    [Fact]
    public async Task Projects_load_together_and_those_the_loader_fails_are_not_checked_as_when_they_load_alone()
    {
        var (together, profile) = await RunAsync("src/App/App.csproj", "src/Bare/Bare.csproj", "src/Empty/Empty.csproj", "src/Lib/Lib.csproj");
        var byPath = together.Projects.ToDictionary(p => p.Path);

        var load = profile.RootElement.GetProperty("phases").EnumerateArray().Single(p => p.GetProperty("phase").GetString() == "load");
        Assert.Equal(4, load.GetProperty("items").GetInt32());          // each once, those it fails too
        Assert.Equal(ProjectStatuses.Checked, byPath["src/App/App.csproj"].Status);
        Assert.Contains(byPath["src/App/App.csproj"].Findings, f => f.Member!.EndsWith("_neverUsed", StringComparison.Ordinal));
        Assert.Equal(ProjectStatuses.Checked, byPath["src/Lib/Lib.csproj"].Status);

        var bare = byPath["src/Bare/Bare.csproj"];
        Assert.Equal(ProjectStatuses.NotChecked, bare.Status);
        Assert.StartsWith("the project's framework references were not resolved when it loaded", bare.NotCheckedReason);
        var empty = byPath["src/Empty/Empty.csproj"];
        Assert.Equal(ProjectStatuses.NotChecked, empty.Status);
        Assert.StartsWith("the project could not load: ", empty.NotCheckedReason);
        Assert.Contains("Compile", empty.NotCheckedReason);

        foreach (var path in new[] { "src/Bare/Bare.csproj", "src/Empty/Empty.csproj" })
        {
            var (alone, _) = await RunAsync(path);
            Assert.Equal(WithoutScratch(alone.Projects.Single().NotCheckedReason), WithoutScratch(byPath[path].NotCheckedReason));
        }

        Assert.Empty(Directory.GetFiles(Repo, "*.sln", SearchOption.AllDirectories));
    }
}
