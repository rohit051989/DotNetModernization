using System.Text.Json;
using Fingerprinting.UnusedCodeAndVulnerabilityAnalysis;
using Fingerprinting.UnusedCodeAndVulnerabilityAnalysis.Cli;
using Microsoft.CodeAnalysis;
using Microsoft.CodeAnalysis.CSharp;
using Microsoft.CodeAnalysis.Text;
using Xunit;

namespace Fingerprinting.Tests;

/// <summary>unused-code-and-vulnerability-analysis's security pass, the parts that need no compiler (38-UNUSED-CODE-AND-VULNERABILITY-ANALYSIS.md Parts E1 and E2): the
/// platform's own checks of pages and web.config, credentials in code from outbound-invocation-inventory, and the
/// filter that drops what the platform already reports.</summary>
public sealed class CodeAnalysisSecurityTests : IDisposable
{
    private readonly string _root = Path.Combine(Path.GetTempPath(), "code-analysis-security-" + Guid.NewGuid().ToString("N"));

    public void Dispose()
    {
        if (Directory.Exists(_root)) Directory.Delete(_root, recursive: true);
    }

    private (string Path, string FullPath) Write(string relative, string text)
    {
        var full = Path.Combine(_root, relative.Replace('/', Path.DirectorySeparatorChar));
        Directory.CreateDirectory(Path.GetDirectoryName(full)!);
        File.WriteAllText(full, text);
        return (relative, full);
    }

    [Fact]
    public void A_web_forms_project_reports_its_page_directives_and_web_config_settings()
    {
        var files = new List<(string Path, string FullPath)>
        {
            Write("site/Web/Web.config", """
                <?xml version="1.0" encoding="utf-8"?>
                <configuration>
                  <!--
                  <system.web>
                    <compilation debug="false" />
                  </system.web>
                  -->
                  <system.web>
                    <compilation debug="true" targetFramework="4.6.1" />
                    <httpRuntime targetFramework="4.6.1" requestValidationMode="2.0" />
                    <pages>
                      <namespaces />
                    </pages>
                  </system.web>
                </configuration>
                """),
            Write("site/Web/Catalog/Edit.aspx", """
                <%@ Page Title="Edit" Language="C#" Debug="true" MasterPageFile="~/Site.Master"
                    ValidateRequest="false" CodeBehind="Edit.aspx.cs" Inherits="Shop.Edit" %>
                <asp:Content runat="server" />
                """),
            Write("site/Web/Default.aspx", """
                <%@ Page Title="Home" Language="C#" ValidateRequest="true" Debug="false" %>
                """),
            // MVC boilerplate in a Views folder is never a finding.
            Write("site/Web/Views/Web.config", """
                <configuration>
                  <system.web>
                    <pages validateRequest="false" enableViewStateMac="false" />
                  </system.web>
                </configuration>
                """),
            Write("site/Web/Broken/Web.config", "<configuration><system.web>"),
        };

        var findings = OwnSecurityRules.Scan(files, "site/Web", []);
        string Describe() => string.Join("; ", findings.Select(f => $"{f.RuleId} {f.Signal} {f.Path}:{f.Line}"));

        Assert.True(findings.Count == 5, Describe());
        Assert.All(findings, f =>
        {
            Assert.Equal(AnalysisPasses.Security, f.Pass);
            Assert.Null(f.Member);
        });
        Assert.Contains(findings, f => f.RuleId == OwnSecurityRules.ConfigDebugOn && f.Path == "site/Web/Web.config" && f.Line == 9 && f.Signal == "DEBUG_ENABLED");
        Assert.Contains(findings, f => f.RuleId == OwnSecurityRules.OldRequestValidationMode && f.Line == 10 && f.Signal == "REQUEST_VALIDATION_DISABLED");
        Assert.Contains(findings, f => f.RuleId == OwnSecurityRules.ViewStateNotEncrypted && f.Line == 11 && f.Signal == "VIEWSTATE_UNPROTECTED");
        Assert.Contains(findings, f => f.RuleId == OwnSecurityRules.PageDebugOn && f.Path == "site/Web/Catalog/Edit.aspx" && f.Line == 1);
        Assert.Contains(findings, f => f.RuleId == OwnSecurityRules.PageRequestValidationOff && f.Path == "site/Web/Catalog/Edit.aspx" && f.Line == 2);
        Assert.DoesNotContain(findings, f => f.Path.Contains("/Views/", StringComparison.Ordinal));
    }

    [Fact]
    public void Page_settings_in_web_config_count_only_where_there_are_pages_and_encryption_set_to_always_is_clean()
    {
        var api = new List<(string Path, string FullPath)>
        {
            Write("api/Web.config", """
                <configuration>
                  <system.web>
                    <compilation debug="true" />
                    <pages validateRequest="false" />
                  </system.web>
                </configuration>
                """),
        };
        var apiFindings = OwnSecurityRules.Scan(api, "api", []);
        Assert.Equal(OwnSecurityRules.ConfigDebugOn, Assert.Single(apiFindings).RuleId);

        var secure = new List<(string Path, string FullPath)>
        {
            Write("secure/Web.config", """
                <configuration>
                  <system.web>
                    <httpRuntime requestValidationMode="4.5" />
                    <pages viewStateEncryptionMode="Always" />
                  </system.web>
                </configuration>
                """),
            Write("secure/Default.aspx", "<%@ Page Language=\"C#\" %>"),
        };
        Assert.Empty(OwnSecurityRules.Scan(secure, "secure", []));
    }

    [Fact]
    public void Credentials_in_code_come_from_outbound_database_invocations_with_a_login_written_in_code()
    {
        using var outbound = JsonDocument.Parse("""
            {
              "projects": [
                {
                  "projectPath": "addin/AddIn.csproj",
                  "invocations": [
                    { "mechanism": "database", "projectPath": "addin/AddIn.csproj",
                      "confidenceReasons": ["connection string written in code"],
                      "database": { "authentication": "credentials" },
                      "callSites": [ { "filePath": "addin/Data.cs", "lineStart": 42, "lineEnd": 42 } ] },
                    { "mechanism": "database", "projectPath": "addin/AddIn.csproj",
                      "confidenceReasons": ["connection string written in code"],
                      "database": { "authentication": "integrated" },
                      "callSites": [ { "filePath": "addin/Data.cs", "lineStart": 50, "lineEnd": 50 } ] },
                    { "mechanism": "database", "projectPath": "addin/AddIn.csproj",
                      "confidenceReasons": ["declared in configuration; no code reference to it found"],
                      "database": { "authentication": "credentials" },
                      "callSites": [] },
                    { "mechanism": "http", "projectPath": "addin/AddIn.csproj", "confidenceReasons": [], "callSites": [] }
                  ]
                }
              ]
            }
            """);

        var site = Assert.Single(CredentialSite.FromOutbound(outbound));
        Assert.Equal(new CredentialSite("addin/AddIn.csproj", "addin/Data.cs", 42), site);

        var finding = Assert.Single(OwnSecurityRules.Scan([], "addin", [site]));
        Assert.Equal(OwnSecurityRules.CredentialInCode, finding.RuleId);
        Assert.Equal("HARDCODED_CREDENTIAL_IN_CODE", finding.Signal);
        Assert.Equal(("addin/Data.cs", 42), (finding.Path, finding.Line));
        Assert.DoesNotContain("password=", finding.Message, StringComparison.OrdinalIgnoreCase);
    }

    [Fact]
    public void Input_written_to_a_control_that_html_encodes_is_not_cross_site_scripting()
    {
        const string source = """
            namespace System.Web.UI.WebControls
            {
                public class WebControl { }
                public class TextBox : WebControl { public virtual string Text { get; set; } }
                public class Label : WebControl { public string Text { get; set; } }
            }

            namespace Shop
            {
                public class NumberBox : System.Web.UI.WebControls.TextBox { public override string Text { get; set; } }

                public class OrdersPage
                {
                    private System.Web.UI.WebControls.TextBox name;
                    private System.Web.UI.WebControls.Label status;
                    private NumberBox amount;

                    public void Show(string input)
                    {
                        name.Text = input;
                        status.Text = input;
                        amount.Text = input;
                        name.Text = Decode(name.Text);
                    }

                    private static string Decode(string html) => html;
                }
            }
            """;
        var tree = CSharpSyntaxTree.ParseText(source);
        var compilation = CSharpCompilation.Create("fixture", [tree], [MetadataReference.CreateFromFile(typeof(object).Assembly.Location)],
            new CSharpCompilationOptions(OutputKind.DynamicallyLinkedLibrary));
        var model = compilation.GetSemanticModel(tree);
        Location At(string text) => Location.Create(tree, new TextSpan(source.IndexOf(text, StringComparison.Ordinal), text.Length));

        Assert.Equal("TextBox.Text", SecurityFalseAlarms.EncodedTarget(model, At("name.Text = input"), CancellationToken.None));
        Assert.Equal("TextBox.Text", SecurityFalseAlarms.EncodedTarget(model, At("name.Text"), CancellationToken.None));
        // A Label renders its text as it is: the finding stays.
        Assert.Null(SecurityFalseAlarms.EncodedTarget(model, At("status.Text = input"), CancellationToken.None));
        // A control derived from TextBox that overrides Text still renders through TextBox.
        Assert.Equal("TextBox.Text", SecurityFalseAlarms.EncodedTarget(model, At("amount.Text = input"), CancellationToken.None));
        // Decoded text is meant to become markup again (a rich editor reads it as HTML): the encoding does not protect it.
        Assert.Null(SecurityFalseAlarms.EncodedTarget(model, At("name.Text = Decode(name.Text)"), CancellationToken.None));
        // Not on an assignment at all.
        Assert.Null(SecurityFalseAlarms.EncodedTarget(model, At("public void Show"), CancellationToken.None));
    }

    [Fact]
    public void A_security_finding_where_the_platform_already_reports_something_is_dropped_with_the_items_name()
    {
        CodeFinding Finding(string pass, string rule, string signal, string path, int line) => new()
        {
            RuleId = rule, Signal = signal, Pass = pass, Severity = "warning", Path = path, Line = line, Column = 1, Member = null, Message = "m",
        };
        var project = new AnalysedProject
        {
            ProjectId = Guid.NewGuid(),
            Path = "app/App.csproj",
            Language = ProjectLanguages.CSharp,
            Status = ProjectStatuses.Checked,
            Findings =
            [
                Finding(AnalysisPasses.Security, "MPS008", "HARDCODED_CREDENTIAL_IN_CODE", "app/Data.cs", 12),
                Finding(AnalysisPasses.Security, "CA5394", "WEAK_RANDOM", "app/Data.cs", 30),
                Finding(AnalysisPasses.UnusedCode, "IDE0051", "UNUSED_PRIVATE_MEMBER", "app/Data.cs", 12),
            ],
        };
        var artifact = new CodeAnalysisArtifact
        {
            ScannerVersion = CodeAnalysisPipeline.ScannerVersion,
            RepositoryId = Guid.NewGuid(),
            RepositorySlug = "app",
            Passes = new CodeAnalysisPasses { UnusedCode = true, Security = true },
            Limits = new CodeAnalysisLimits { FileSeconds = 25 },
            Summary = CodeAnalysisPipeline.Summarise([project]),
            Projects = [project],
        };

        var filtered = AlreadyReportedFilter.Apply(artifact,
        [
            new ReportedLocation(@"app\Data.cs", 11, 13, "HARDCODED_CONNECTION_STRING", "Connection string in code"),
            new ReportedLocation("other/Data.cs", 30, 30, "X", "Elsewhere"),
        ]);

        var result = Assert.Single(filtered.Projects);
        Assert.Equal(new[] { "CA5394", "IDE0051" }, result.Findings.Select(f => f.RuleId).Order(StringComparer.Ordinal).ToArray());
        var dropped = Assert.Single(result.Dropped);
        Assert.Equal(DropReasons.AlreadyReported, dropped.Reason);
        Assert.Equal(AnalysisPasses.Security, dropped.Pass);
        Assert.Equal("MPS008", dropped.RuleId);
        Assert.Contains("'Connection string in code'", dropped.Detail);
        Assert.Equal(1, filtered.Summary.AlreadyReportedCount);
        Assert.Equal(1, filtered.Summary.SecurityDroppedCount);
        Assert.Equal(1, filtered.Summary.SecurityFindingCount);
        Assert.Equal(2, filtered.Summary.FindingCount);
        Assert.Empty(CodeAnalysisCli.Problems(filtered));

        // With the security pass off nothing is touched.
        var off = artifact with { Passes = new CodeAnalysisPasses { UnusedCode = true, Security = false } };
        Assert.Same(off, AlreadyReportedFilter.Apply(off, [new ReportedLocation("app/Data.cs", 1, 100, "X", "Y")]));
    }
}
