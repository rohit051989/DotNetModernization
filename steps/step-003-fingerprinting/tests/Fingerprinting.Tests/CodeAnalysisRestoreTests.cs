using Fingerprinting.UnusedCodeAndVulnerabilityAnalysis;
using Xunit;

namespace Fingerprinting.Tests;

/// <summary>unused-code-and-vulnerability-analysis — the SDK-style projects of the copy restored together in one
/// <c>dotnet restore</c>, and a project that does not restore still failing alone with its own reason
/// (38-UNUSED-CODE-AND-VULNERABILITY-ANALYSIS.md Part A). Offline: the only package source is an empty folder.</summary>
public sealed class CodeAnalysisRestoreTests : IDisposable
{
    private static readonly TimeSpan Limit = TimeSpan.FromSeconds(120);

    private readonly string _root = Path.Combine(Path.GetTempPath(), "code-analysis-restore-" + Guid.NewGuid().ToString("N"));
    private string Repo => Path.Combine(_root, "repo");
    private string Packages => Path.Combine(_root, "packages");

    public CodeAnalysisRestoreTests()
    {
        Directory.CreateDirectory(Path.Combine(_root, "no-packages"));
        // An absolute path: the copy is not where the repository is.
        Write("nuget.config", $"""
            <?xml version="1.0" encoding="utf-8"?>
            <configuration>
              <packageSources>
                <clear />
                <add key="local" value="{Path.Combine(_root, "no-packages")}" />
              </packageSources>
            </configuration>
            """);
        Write("src/Shop/Shop.csproj", Sdk(references: """<ProjectReference Include="..\Shared\Shared.csproj" />"""));
        Write("src/Shared/Shared.csproj", Sdk());
        Write("tools/Report/Report.vbproj", Sdk());
    }

    public void Dispose()
    {
        if (Directory.Exists(_root)) Directory.Delete(_root, recursive: true);
    }

    private static string Sdk(string references = "") => $"""
        <Project Sdk="Microsoft.NET.Sdk">
          <PropertyGroup><TargetFramework>net10.0</TargetFramework></PropertyGroup>
          <ItemGroup>{references}</ItemGroup>
        </Project>
        """;

    private void Write(string relative, string text)
    {
        var path = Path.Combine(Repo, relative.Replace('/', Path.DirectorySeparatorChar));
        Directory.CreateDirectory(Path.GetDirectoryName(path)!);
        File.WriteAllText(path, text);
    }

    private static readonly string[] Projects = ["src/Shared/Shared.csproj", "src/Shop/Shop.csproj", "tools/Report/Report.vbproj"];

    [Fact]
    public async Task Every_project_is_restored_in_one_pass_and_the_solution_it_used_is_removed()
    {
        using var scratch = ScratchRepository.Copy(Repo, Path.Combine(_root, "scratch"));
        Assert.All(Projects, p => Assert.False(scratch.IsRestored(p)));

        await scratch.RestoreTogetherAsync(Projects, Packages, Limit, CancellationToken.None);

        Assert.All(Projects, p => Assert.True(scratch.IsRestored(p), p));
        Assert.Empty(Directory.GetFiles(scratch.Root, "*.sln"));
        foreach (var project in Projects)
        {
            Assert.Null(await scratch.RestoreAsync(project, Packages, Limit, CancellationToken.None));
        }
    }

    [Fact]
    public async Task A_project_that_does_not_restore_fails_alone_with_its_own_reason_and_the_others_are_restored()
    {
        Write("src/Broken/Broken.csproj", Sdk(references: """<PackageReference Include="No.Such.Package" Version="1.0.0" />"""));
        string[] projects = [.. Projects, "src/Broken/Broken.csproj"];
        using var scratch = ScratchRepository.Copy(Repo, Path.Combine(_root, "scratch"));

        await scratch.RestoreTogetherAsync(projects, Packages, Limit, CancellationToken.None);

        Assert.All(Projects, p => Assert.True(scratch.IsRestored(p), p));
        // NuGet writes the restore file of a failed project too, with the error in it: that is not restored.
        Assert.True(File.Exists(Path.Combine(scratch.Root, "src", "Broken", "obj", "project.assets.json")));
        Assert.False(scratch.IsRestored("src/Broken/Broken.csproj"));

        var failure = await scratch.RestoreAsync("src/Broken/Broken.csproj", Packages, Limit, CancellationToken.None);
        Assert.NotNull(failure);
        Assert.StartsWith("restore failed: error NU1101: Unable to find package No.Such.Package.", failure);
        Assert.DoesNotContain(scratch.Root, failure, StringComparison.OrdinalIgnoreCase);
        Assert.Null(await scratch.RestoreAsync("src/Shop/Shop.csproj", Packages, Limit, CancellationToken.None));
    }

    [Fact]
    public void The_solution_lists_each_project_once_under_its_own_name_and_the_one_configuration()
    {
        var solution = ScratchRepository.SolutionOf(["a/A.csproj", "b/B.vbproj"]);

        Assert.Contains("""= "project1", "a\A.csproj", "{00000000-0000-0000-0000-000000000001}" """.TrimEnd(), solution);
        Assert.Contains("""= "project2", "b\B.vbproj", "{00000000-0000-0000-0000-000000000002}" """.TrimEnd(), solution);
        Assert.Contains("{00000000-0000-0000-0000-000000000002}.Debug|Any CPU.Build.0 = Debug|Any CPU", solution);
    }
}
