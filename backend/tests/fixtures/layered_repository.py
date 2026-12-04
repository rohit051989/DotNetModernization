"""A made-up layered .NET Framework repository shaped like the one a conversion review reported on (2026-12-03, findings 3
to 9; tests/test_layered_conversion.py). Nothing here comes from a client's code.

    Core/          old-style class library, packages.config: Legacy.Logging 2.0.1 (retired by its publisher, who names
                   Modern.Logging), Newtonsoft.Json 9.0.1 (a newer version supports the target)
    Common/        old-style class library, packages.config: Legacy.Logging 2.0.1 and Legacy.WebApi 5.2.2 (no version
                   supports the target); a vendor assembly referenced by path (unknown on Linux)
    Data/          old-style class library: a directory lookup that is not the signed-in user's (left unchanged, a
                   framework-only API), DateTime.Now in several places with two distinct behaviours
    Services/      a classic ASP.NET WCF web project (the web application project type GUID, web.config, packages.config as
                   Content): two services, each a .svc file with its contract; Legacy.Logging 2.0.1, Legacy.WebApi 5.2.2
                   and Newtonsoft.Json 9.0.1 referenced by HintPath into packages/, only the last listed in its
                   packages.config; a hard-coded Windows path
    Core.Tests/, Services.Tests/   MSTest projects of Core and Services, left out of the conversion's scope by the test
    Build/Scan.proj  an MSBuild file that is not a .NET project: never converted by this track, and left out of the
                   scope by the test as well (as the reviewed scope did)

All.sln lists every project. FEED is the repository's one package feed; LOOKUPS is what it says, for the scan's offline
lookups.
"""
from pathlib import Path

WEB_GUIDS = "{349c5851-65df-11da-9384-00065b846f21};{fae04ec0-301f-11d3-bf4b-00c04f79efbc}"

OLD_STYLE = """<?xml version="1.0" encoding="utf-8"?>
<Project ToolsVersion="15.0" DefaultTargets="Build" xmlns="http://schemas.microsoft.com/developer/msbuild/2003">
  <Import Project="$(MSBuildExtensionsPath)\\$(MSBuildToolsVersion)\\Microsoft.Common.props" />
  <PropertyGroup>
    <ProjectGuid>{guid}</ProjectGuid>
    <OutputType>Library</OutputType>
    <RootNamespace>{name}</RootNamespace>
    <AssemblyName>{name}</AssemblyName>
    <TargetFrameworkVersion>v4.7</TargetFrameworkVersion>{extra}
  </PropertyGroup>
  <ItemGroup>
{references}
  </ItemGroup>
  <ItemGroup>
{compile}
  </ItemGroup>{more}
  <Import Project="$(MSBuildToolsPath)\\Microsoft.CSharp.targets" />
</Project>
"""

GUIDS = {
    "Core": "{11111111-0000-0000-0000-000000000001}", "Common": "{11111111-0000-0000-0000-000000000002}",
    "Data": "{11111111-0000-0000-0000-000000000003}", "Services": "{11111111-0000-0000-0000-000000000004}",
    "Core.Tests": "{11111111-0000-0000-0000-000000000005}", "Services.Tests": "{11111111-0000-0000-0000-000000000006}",
    "Scan": "{11111111-0000-0000-0000-000000000007}",
}


def _project(name: str, references: list[str], compile_: list[str], extra: str = "", more: str = "") -> str:
    return OLD_STYLE.format(name=name, guid=GUIDS[name], extra=extra, more=more,
                            references="\n".join(f"    {r}" for r in references),
                            compile="\n".join(f'    <Compile Include="{c}" />' for c in compile_))


def _hint(package: str, version: str, assembly: str | None = None, folder: str = "net45") -> str:
    assembly = assembly or package
    return (f'<Reference Include="{assembly}"><HintPath>..\\packages\\{package}.{version}\\lib\\{folder}\\{assembly}.dll'
            '</HintPath></Reference>')


def _packages(*pairs: tuple[str, str]) -> str:
    return ('<?xml version="1.0" encoding="utf-8"?>\n<packages>\n'
            + "".join(f'  <package id="{i}" version="{v}" targetFramework="net47" />\n' for i, v in pairs)
            + "</packages>\n")


def _ref(name: str) -> str:
    return f'<ProjectReference Include="..\\{name}\\{name}.csproj"><Project>{GUIDS[name]}</Project><Name>{name}</Name></ProjectReference>'


def _test_project(name: str, tested: str) -> str:
    return _project(name, [
        '<Reference Include="System" />',
        '<Reference Include="Microsoft.VisualStudio.QualityTools.UnitTestFramework" />',
        _ref(tested),
    ], [f"{tested}Tests.cs"], extra="\n    <ProjectTypeGuids>{3AC096D0-A1C2-E12C-1390-A8335801FDAB};"
                                     "{FAE04EC0-301F-11D3-BF4B-00C04F79EFBC}</ProjectTypeGuids>")


def _service(name: str) -> dict[str, str]:
    return {
        f"Services/I{name}Service.cs": f"""using System.ServiceModel;

namespace Services
{{
    [ServiceContract]
    public interface I{name}Service
    {{
        [OperationContract]
        string Get{name}(string id);
    }}
}}
""",
        f"Services/{name}Service.svc.cs": f"""using Core;

namespace Services
{{
    public class {name}Service : I{name}Service
    {{
        public string Get{name}(string id)
        {{
            Log.Write("{name.lower()} " + id);
            return id;
        }}
    }}
}}
""",
        f"Services/{name}Service.svc": f'<%@ ServiceHost Language="C#" Service="Services.{name}Service" '
                                       f'CodeBehind="{name}Service.svc.cs" %>\n',
    }


SOLUTION_PROJECTS = [("Core", "Core\\Core.csproj"), ("Common", "Common\\Common.csproj"), ("Data", "Data\\Data.csproj"),
                     ("Services", "Services\\Services.csproj"), ("Core.Tests", "Core.Tests\\Core.Tests.csproj"),
                     ("Services.Tests", "Services.Tests\\Services.Tests.csproj"), ("Scan", "Build\\Scan.proj")]


def _solution() -> str:
    lines = ["", "Microsoft Visual Studio Solution File, Format Version 12.00", "# Visual Studio Version 17"]
    for name, path in SOLUTION_PROJECTS:
        kind = "{E24C65DC-7377-472B-9ABA-BC803B73C61A}" if name == "Services" else "{FAE04EC0-301F-11D3-BF4B-00C04F79EFBC}"
        lines += [f'Project("{kind}") = "{name}", "{path}", "{GUIDS[name]}"', "EndProject"]
    lines += ["Global", "EndGlobal", ""]
    return "\r\n".join(lines)


FILES = {
    "All.sln": _solution(),

    # ---- the libraries
    "Core/Core.csproj": _project("Core", [
        '<Reference Include="System" />', _hint("Legacy.Logging", "2.0.1"), _hint("Newtonsoft.Json", "9.0.1"),
    ], ["Log.cs", "Clock.cs"], more='\n  <ItemGroup>\n    <None Include="packages.config" />\n  </ItemGroup>'),
    "Core/packages.config": _packages(("Legacy.Logging", "2.0.1"), ("Newtonsoft.Json", "9.0.1")),
    "Core/Log.cs": """using Legacy.Logging;

namespace Core
{
    public static class Log
    {
        public static void Write(string text) => LegacyLog.Write(text);
    }
}
""",
    "Core/Clock.cs": """using System;

namespace Core
{
    public static class Clock
    {
        public static string Stamp() => DateTime.Now.ToString("yyyy-MM-dd HH:mm");
        public static string Day() => DateTime.Now.ToString("yyyy-MM-dd");
        public static bool Expired(DateTime until) => DateTime.Now > until;
        public static bool Late(DateTime due) => DateTime.Now > due;
    }
}
""",
    "Common/Common.csproj": _project("Common", [
        '<Reference Include="System" />', _hint("Legacy.Logging", "2.0.1"), _hint("Legacy.WebApi", "5.2.2", "System.Web.Http"),
        '<Reference Include="Vendor.Crypto"><HintPath>..\\lib\\Vendor.Crypto.dll</HintPath></Reference>',
        _ref("Core"),
    ], ["Cipher.cs"], more='\n  <ItemGroup>\n    <None Include="packages.config" />\n  </ItemGroup>'),
    "Common/packages.config": _packages(("Legacy.Logging", "2.0.1"), ("Legacy.WebApi", "5.2.2")),
    "Common/Cipher.cs": """namespace Common
{
    public static class Cipher
    {
        public static string Seal(string text) => Vendor.Crypto.Seal.Apply(text);
    }
}
""",
    "lib/Vendor.Crypto.dll": "not a real assembly: a vendor's assembly kept in the repository\n",
    "Data/Data.csproj": _project("Data", [
        '<Reference Include="System" />', '<Reference Include="System.DirectoryServices" />', _ref("Core"),
    ], ["People.cs", "DirectoryHelper.cs", "PersonLookup.cs"]),
    # Shaped like the reviewed code's directory lookups (2026-12-04): the code's own helper searches with any filter, as
    # the process account; the service reads one account's groups (memberof) through it, the account passed in by the
    # caller; and it looks up other people: a group's members, each member's details.
    "Data/DirectoryHelper.cs": """using System.Collections;
using System.Collections.Generic;
using System.DirectoryServices;

namespace Data
{
    public static class DirectoryHelper
    {
        public static List<Dictionary<string, string>> Search(Hashtable filters, string[] properties, bool multi)
        {
            var entry = new DirectoryEntry("LDAP://directory.client-a.example", null, null, AuthenticationTypes.Secure);
            var searcher = new DirectorySearcher(entry);
            searcher.PropertiesToLoad.AddRange(properties);
            var found = new List<Dictionary<string, string>>();
            foreach (SearchResult result in searcher.FindAll())
            {
                var row = new Dictionary<string, string>();
                foreach (string key in properties)
                    row[key] = string.Join("|", result.Properties[key].Cast<object>());
                found.Add(row);
            }
            return found;
        }
    }
}
""",
    "Data/PersonLookup.cs": """using System.Collections;
using System.Collections.Generic;

namespace Data
{
    public class PersonLookup
    {
        public List<string> GetTeamCodesByAccountId(string accountId)
        {
            string login = accountId.Substring(accountId.IndexOf('\\\\') + 1);
            var filters = new Hashtable();
            filters.Add("samaccountname", login);
            string[] properties = { "memberof" };
            var found = DirectoryHelper.Search(filters, properties, true);
            var codes = new List<string>();
            foreach (string group in found[0]["memberof"].Split('|'))
                if (group.IndexOf("CN=GRP_TEAM-") == 0) codes.Add(group.Substring(12, group.IndexOf(',') - 12));
            return codes;
        }

        public List<string> GetTeamMembers(string teamCode)
        {
            var filters = new Hashtable();
            filters.Add("samaccountname", "GRP_TEAM-" + teamCode);
            string[] properties = { "samaccountname", "member" };
            var found = DirectoryHelper.Search(filters, properties, true);
            return new List<string>(found[0]["member"].Split('|'));
        }

        public string GetPersonMail(string distinguishedName)
        {
            var filters = new Hashtable();
            filters.Add("distinguishedname", distinguishedName);
            string[] properties = { "userprincipalname", "mail" };
            return DirectoryHelper.Search(filters, properties, false)[0]["mail"];
        }
    }
}
""",
    "Data/People.cs": """using System.DirectoryServices;

namespace Data
{
    public static class People
    {
        public static string Mail(string account)
        {
            using (var searcher = new DirectorySearcher("(sAMAccountName=" + account + ")"))
            {
                SearchResult found = searcher.FindOne();
                return found == null ? null : (string)found.Properties["mail"][0];
            }
        }
    }
}
""",

    # ---- the WCF web project
    "Services/Services.csproj": _project("Services", [
        '<Reference Include="System" />', '<Reference Include="System.ServiceModel" />', '<Reference Include="System.Web" />',
        _hint("Legacy.Logging", "2.0.1"), _hint("Legacy.WebApi", "5.2.2", "System.Web.Http"), _hint("Newtonsoft.Json", "9.0.1"),
        _ref("Core"), _ref("Common"), _ref("Data"),
    ], ["IQuoteService.cs", "QuoteService.svc.cs", "IAccountService.cs", "AccountService.svc.cs", "Settings.cs"],
        extra=f"\n    <ProjectTypeGuids>{WEB_GUIDS}</ProjectTypeGuids>",
        more='\n  <ItemGroup>\n    <Content Include="QuoteService.svc" />\n    <Content Include="AccountService.svc" />\n'
             '    <Content Include="Web.config" />\n    <Content Include="packages.config" />\n  </ItemGroup>'),
    # Only Newtonsoft.Json is listed: the two others are referenced by HintPath alone, as the reviewed web project did.
    "Services/packages.config": _packages(("Newtonsoft.Json", "9.0.1")),
    **_service("Quote"),
    **_service("Account"),
    "Services/Settings.cs": """namespace Services
{
    public static class Settings
    {
        public static string LogFolder() => "D:\\\\Logs\\\\Services";
    }
}
""",
    "Services/Web.config": """<?xml version="1.0"?>
<configuration>
  <system.serviceModel>
    <services>
      <service name="Services.QuoteService">
        <endpoint address="" binding="basicHttpBinding" contract="Services.IQuoteService" />
      </service>
      <service name="Services.AccountService">
        <endpoint address="" binding="basicHttpBinding" contract="Services.IAccountService" />
      </service>
    </services>
  </system.serviceModel>
</configuration>
""",

    # ---- the test projects, left out of scope
    "Core.Tests/Core.Tests.csproj": _test_project("Core.Tests", "Core"),
    "Core.Tests/CoreTests.cs": """using Microsoft.VisualStudio.TestTools.UnitTesting;

namespace Core.Tests
{
    [TestClass]
    public class ClockTests
    {
        [TestMethod]
        public void StampHasMinutes() => Assert.AreEqual(16, Core.Clock.Stamp().Length);
    }
}
""",
    "Services.Tests/Services.Tests.csproj": _test_project("Services.Tests", "Services"),
    "Services.Tests/ServicesTests.cs": """using Microsoft.VisualStudio.TestTools.UnitTesting;

namespace Services.Tests
{
    [TestClass]
    public class QuoteServiceTests
    {
        [TestMethod]
        public void ReturnsTheId() => Assert.AreEqual("1", new Services.QuoteService().GetQuote("1"));
    }
}
""",

    # ---- not a .NET project
    "Build/Scan.proj": """<Project xmlns="http://schemas.microsoft.com/developer/msbuild/2003">
  <Target Name="Scan"><Message Text="static analysis" /></Target>
</Project>
""",
}

TEST_PROJECTS = ["Core.Tests/Core.Tests.csproj", "Services.Tests/Services.Tests.csproj"]
LIBRARIES = ["Common/Common.csproj", "Core/Core.csproj", "Data/Data.csproj"]
WEB_PROJECT = "Services/Services.csproj"
NOT_CONVERTED = ["Build/Scan.proj"]
SCOPE_EXCLUDED = TEST_PROJECTS + NOT_CONVERTED

FEED = "https://feed.client-a.example/{tag}"


def _version(version: str, framework: str, deprecation: dict | None = None) -> dict:
    return {"version": version, "listed": True, "dependencyFrameworks": [framework], "libFrameworks": [framework],
            "dependencies": [{"framework": framework, "packages": []}],
            **({"deprecation": deprecation} if deprecation else {})}


RETIRED = {"reasons": ["Legacy"], "message": "No longer maintained.", "alternateId": "Modern.Logging",
           "alternateRange": "[3.0.0, )"}

# What the feed says, per package (lower-case id): {version: its metadata}, newest first.
LOOKUPS = {
    "legacy.logging": {"2.0.1": _version("2.0.1", "net45", RETIRED)},
    "modern.logging": {"3.0.0": _version("3.0.0", "netstandard2.0")},
    "legacy.webapi": {"5.2.9": _version("5.2.9", "net45"), "5.2.2": _version("5.2.2", "net45")},
    "newtonsoft.json": {"13.0.1": _version("13.0.1", "netstandard2.0"), "9.0.1": _version("9.0.1", "net45")},
}


def write(root: Path, tag: str = "local") -> None:
    files = {**FILES, "nuget.config": '<?xml version="1.0" encoding="utf-8"?>\n<configuration>\n  <packageSources>\n'
                                      '    <clear />\n'
                                      f'    <add key="client-a" value="{FEED.format(tag=tag)}" />\n'
                                      '  </packageSources>\n</configuration>\n'}
    for rel, body in files.items():
        (root / rel).parent.mkdir(parents=True, exist_ok=True)
        (root / rel).write_text(body, encoding="utf-8")
