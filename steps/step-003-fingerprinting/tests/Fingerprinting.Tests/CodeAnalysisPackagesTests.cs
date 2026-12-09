using System.IO.Compression;
using System.Xml.Linq;
using Fingerprinting.UnusedCodeAndVulnerabilityAnalysis;
using Xunit;

namespace Fingerprinting.Tests;

/// <summary>unused-code-and-vulnerability-analysis — a packages.config project's packages put where its project file looks for them, from the
/// packages already on the machine, never downloaded (38-UNUSED-CODE-AND-VULNERABILITY-ANALYSIS.md Part B1).</summary>
public sealed class CodeAnalysisPackagesTests : IDisposable
{
    private readonly string _root = Path.Combine(Path.GetTempPath(), "code-analysis-packages-" + Guid.NewGuid().ToString("N"));
    private string Repo => Path.Combine(_root, "repo");
    private string Extracted => Path.Combine(_root, "global-packages");
    private string Downloads => Path.Combine(_root, "dependency-cache-packages");

    public CodeAnalysisPackagesTests()
    {
        Write(Repo, "src/App/App.csproj", """
            <?xml version="1.0" encoding="utf-8"?>
            <Project ToolsVersion="15.0" xmlns="http://schemas.microsoft.com/developer/msbuild/2003">
              <Import Project="..\..\packages\Fake.Build.2.0.0\build\Fake.Build.props" Condition="Exists('..\..\packages\Fake.Build.2.0.0\build\Fake.Build.props')" />
              <ItemGroup>
                <Reference Include="Fake.Lib">
                  <HintPath>..\..\packages\Fake.Lib.1.2.0\lib\net45\Fake.Lib.dll</HintPath>
                </Reference>
                <Reference Include="Short.Version">
                  <HintPath>..\..\packages\Short.Version.1.2\lib\net45\Short.Version.dll</HintPath>
                </Reference>
                <Reference Include="Unplaceable">
                  <HintPath>$(SolutionDir)\packages\Unplaceable.1.0.0\lib\net45\Unplaceable.dll</HintPath>
                </Reference>
              </ItemGroup>
            </Project>
            """);
        Write(Repo, "src/App/packages.config", """
            <?xml version="1.0" encoding="utf-8"?>
            <packages>
              <package id="Fake.Lib" version="1.2.0" targetFramework="net45" />
              <package id="Fake.Build" version="2.0.0" targetFramework="net45" />
              <package id="Short.Version" version="1.2" targetFramework="net45" />
              <package id="Missing.Pkg" version="3.0.0" targetFramework="net45" />
            </packages>
            """);

        // NuGet's extracted layout, lower-case id and normalised version.
        Write(Extracted, "fake.lib/1.2.0/lib/net45/Fake.Lib.dll", "not really a dll");
        Write(Extracted, "short.version/1.2.0/lib/net45/Short.Version.dll", "not really a dll");

        // dependency-assessment's download cache: one folder per feed, the .nupkg only.
        var nupkgFolder = Path.Combine(Downloads, "0123456789ab", "fake.build", "2.0.0");
        Directory.CreateDirectory(nupkgFolder);
        using var zip = ZipFile.Open(Path.Combine(nupkgFolder, "fake.build.2.0.0.nupkg"), ZipArchiveMode.Create);
        using var writer = new StreamWriter(zip.CreateEntry("build/Fake.Build.props").Open());
        writer.Write("<Project />");
    }

    public void Dispose()
    {
        if (Directory.Exists(_root)) Directory.Delete(_root, recursive: true);
    }

    private static void Write(string root, string relative, string text)
    {
        var path = Path.Combine(root, relative.Replace('/', Path.DirectorySeparatorChar));
        Directory.CreateDirectory(Path.GetDirectoryName(path)!);
        File.WriteAllText(path, text);
    }

    private IReadOnlyList<PackageCache> Caches => [new PackageCache(Extracted), new PackageCache(Downloads, FeedKeyed: true)];

    private string Project => Path.Combine(Repo, "src", "App", "App.csproj");

    [Fact]
    public void Puts_each_package_where_the_project_file_looks_for_it_and_reports_the_rest()
    {
        var result = PackagesConfigRestore.Restore(Project, Caches);

        Assert.Equal(3, result.Restored);
        Assert.Equal(0, result.AlreadyPresent);
        Assert.Equal(new[] { "Missing.Pkg 3.0.0" }, result.NotFound.ToArray());
        Assert.True(File.Exists(Path.Combine(Repo, "packages", "Fake.Lib.1.2.0", "lib", "net45", "Fake.Lib.dll")), "copied from the extracted layout");
        Assert.True(File.Exists(Path.Combine(Repo, "packages", "Short.Version.1.2", "lib", "net45", "Short.Version.dll")),
            "found under NuGet's normalised version (1.2 → 1.2.0), placed under the folder the HintPath names");
        Assert.True(File.Exists(Path.Combine(Repo, "packages", "Fake.Build.2.0.0", "build", "Fake.Build.props")), "unpacked from the .nupkg");
        Assert.False(Directory.Exists(Path.Combine(Repo, "packages", "Missing.Pkg.3.0.0")));
    }

    [Fact]
    public void A_second_restore_finds_the_packages_already_in_place()
    {
        PackagesConfigRestore.Restore(Project, Caches);
        var again = PackagesConfigRestore.Restore(Project, Caches);

        Assert.Equal(0, again.Restored);
        Assert.Equal(3, again.AlreadyPresent);
    }

    [Fact]
    public void Folders_named_through_an_msbuild_property_are_left_out()
    {
        var folders = PackagesConfigRestore.ReferencedFolders(Project);

        Assert.Equal(new[] { "Fake.Build.2.0.0", "Fake.Lib.1.2.0", "Short.Version.1.2" }, folders.Keys.Order(StringComparer.Ordinal).ToArray());
        Assert.True(PackagesConfigRestore.Applies(Project));
    }

    [Fact]
    public void A_legacy_project_loses_the_compiler_package_imports_and_the_nuget_import_check_in_the_copy_only()
    {
        Write(Repo, "src/Web/Web.csproj", """
            <?xml version="1.0" encoding="utf-8"?>
            <Project ToolsVersion="15.0" xmlns="http://schemas.microsoft.com/developer/msbuild/2003">
              <Import Project="..\..\packages\Microsoft.Net.Compilers.2.1.0\build\Microsoft.Net.Compilers.props" Condition="Exists('x')" />
              <Import Project="..\..\packages\Other.1.0.0\build\Other.props" />
              <Import Project="$(MSBuildBinPath)\Microsoft.CSharp.targets" />
              <Target Name="EnsureNuGetPackageBuildImports" BeforeTargets="PrepareForBuild">
                <Error Text="missing" />
              </Target>
            </Project>
            """);
        var original = File.ReadAllText(Path.Combine(Repo, "src", "Web", "Web.csproj"));
        using var scratch = ScratchRepository.Copy(Repo, Path.Combine(_root, "scratch"));

        var removed = scratch.PrepareLegacyProject("src/Web/Web.csproj");

        Assert.Equal(2, removed.Count);
        var copied = File.ReadAllText(scratch.PathOf("src/Web/Web.csproj"));
        Assert.DoesNotContain("Microsoft.Net.Compilers", copied);
        Assert.DoesNotContain("EnsureNuGetPackageBuildImports", copied);
        Assert.Contains("Other.props", copied);
        Assert.Contains("Microsoft.CSharp.targets", copied);
        Assert.Equal(original, File.ReadAllText(Path.Combine(Repo, "src", "Web", "Web.csproj")));
        Assert.Empty(scratch.PrepareLegacyProject("src/Web/Web.csproj"));
    }

    [Fact]
    public void A_reference_to_a_missing_file_or_project_uses_the_assembly_committed_in_bin_in_the_copy_only()
    {
        Write(Repo, "site/Web/Web.csproj", """
            <?xml version="1.0" encoding="utf-8"?>
            <Project ToolsVersion="15.0" xmlns="http://schemas.microsoft.com/developer/msbuild/2003">
              <ItemGroup>
                <Reference Include="Vendor.Grid, Version=14.2.0.0, Culture=neutral">
                  <HintPath>..\..\..\Program Files\Vendor\Vendor.Grid.dll</HintPath>
                </Reference>
                <Reference Include="Vendor.Missing">
                  <HintPath>..\..\..\Program Files\Vendor\Vendor.Missing.dll</HintPath>
                </Reference>
                <Reference Include="Local.Lib">
                  <HintPath>lib\Local.Lib.dll</HintPath>
                </Reference>
                <Reference Include="Built.Lib">
                  <HintPath>$(SolutionDir)\Built.Lib.dll</HintPath>
                </Reference>
                <ProjectReference Include="..\..\Elsewhere\Shared.Lib\Shared.Lib.csproj">
                  <Name>Shared.Lib</Name>
                </ProjectReference>
                <ProjectReference Include="..\Present\Present.csproj" />
              </ItemGroup>
            </Project>
            """);
        Write(Repo, "site/Present/Present.csproj", "<Project />");
        Write(Repo, "site/Web/lib/Local.Lib.dll", "not really a dll");
        Write(Repo, "site/Web/bin/Vendor.Grid.dll", "not really a dll");
        Write(Repo, "site/Web/bin/Shared.Lib.dll", "not really a dll");
        Write(Repo, "site/Web/bin/Local.Lib.dll", "not really a dll");
        Write(Repo, "site/Web/bin/Web.pdb", "not an assembly");
        Write(Repo, "site/Web/bin/Release/Web.dll", "build output");
        var original = File.ReadAllText(Path.Combine(Repo, "site", "Web", "Web.csproj"));
        using var scratch = ScratchRepository.Copy(Repo, Path.Combine(_root, "scratch"));

        Assert.True(File.Exists(scratch.PathOf("site/Web/bin/Vendor.Grid.dll")));
        Assert.False(File.Exists(scratch.PathOf("site/Web/bin/Web.pdb")));
        Assert.False(Directory.Exists(scratch.PathOf("site/Web/bin/Release")));
        Assert.Null(scratch.RelativeOf(scratch.PathOf("site/Web/bin/Vendor.Grid.dll")));

        var redirected = scratch.UseCommittedAssemblies("site/Web/Web.csproj");

        Assert.Equal(new[] { "Shared.Lib", "Vendor.Grid" }, redirected);
        var copied = XDocument.Load(scratch.PathOf("site/Web/Web.csproj"));
        var hints = copied.Descendants().Where(e => e.Name.LocalName == "HintPath").Select(e => e.Value.Trim()).ToList();
        Assert.Contains(@"bin\Vendor.Grid.dll", hints);
        Assert.Contains(@"bin\Shared.Lib.dll", hints);
        Assert.Contains(@"..\..\..\Program Files\Vendor\Vendor.Missing.dll", hints);
        Assert.Contains(@"lib\Local.Lib.dll", hints);
        Assert.Contains(@"$(SolutionDir)\Built.Lib.dll", hints);
        var projectReferences = copied.Descendants().Where(e => e.Name.LocalName == "ProjectReference").ToList();
        Assert.Equal(@"..\Present\Present.csproj", Assert.Single(projectReferences).Attribute("Include")!.Value);
        Assert.Equal(original, File.ReadAllText(Path.Combine(Repo, "site", "Web", "Web.csproj")));
        Assert.Empty(scratch.UseCommittedAssemblies("site/Web/Web.csproj"));
    }

    [Fact]
    public void A_failed_restore_is_explained_by_its_error_line_without_the_scratch_folder()
    {
        const string root = @"C:\Users\someone\AppData\Local\ModernizationPlatform\code-analysis-scratch\0123abcd";
        var output = string.Join("\n",
            root + @"\svc\App.csproj : warning MSB4011: ""Sdk.props"" cannot be imported again. This is most likely a build authoring error.",
            "  " + root + @"\svc\App.csproj : error NU1101: Unable to find package Microsoft.NETCore.App.Ref. No packages exist with this id in source(s): offline [" + root + @"\svc\App.csproj]",
            "");

        Assert.Equal("error NU1101: Unable to find package Microsoft.NETCore.App.Ref. No packages exist with this id in source(s): offline",
            ScratchRepository.RestoreErrorLine(output, root));
        Assert.Equal(@"error: the file svc\App.csproj is locked", ScratchRepository.RestoreErrorLine("error: the file " + root + @"\svc\App.csproj is locked", root));
        Assert.Null(ScratchRepository.RestoreErrorLine(root + @"\App.csproj : warning NU1603: a build authoring error, only a warning", root));
    }

    [Theory]
    [InlineData("1.2", new[] { "1.2", "1.2.0" })]
    [InlineData("1.2.3.0", new[] { "1.2.3.0", "1.2.3" })]
    [InlineData("4.6.1", new[] { "4.6.1" })]
    [InlineData("2.0.0-Beta1", new[] { "2.0.0-beta1" })]
    public void Versions_are_tried_as_written_and_normalised(string version, string[] expected)
    {
        Assert.Equal(expected, PackagesConfigRestore.Versions(version).ToArray());
    }
}
