"""Writes signal-registry-1.19.0.json from 1.18.0.

1.19.0 (additive): the fourteen signals of unused-code-and-vulnerability-analysis
(38-UNUSED-CODE-AND-VULNERABILITY-ANALYSIS.md), which writes them into fingerprint_signals under its own producer
name, UnusedCodeAndVulnerabilityAnalysis, rather than as a step 3 extractor:
- UNUSED_PRIVATE_MEMBER and SERIALIZATION_METHOD_WITHOUT_PROPERTY (the unused-code pass, Part B);
- the eleven signals of its security pass (Part F);
- UNREFERENCED_PUBLIC_CODE (the public-code pass, Part N).
They were first written on a branch as 1.15.0 to 1.18.0; each of those versions went to other signals when the
branch took main's (1.18.0 is CredentialExtractor's), so they arrive here together, under the step's current name.

Run from this folder:  python make_signal_registry_1_19_0.py
"""
import json
from pathlib import Path

HERE = Path(__file__).parent
registry = json.loads((HERE / "signal-registry-1.18.0.json").read_text(encoding="utf-8"))
registry["registry_version"] = "1.19.0"

UNUSED_CODE_AND_VULNERABILITY_SIGNALS = json.loads(r"""
[
    {
        "name": "UNUSED_PRIVATE_MEMBER",
        "category": "SOURCE_CONSTRUCT",
        "type": "DIAGNOSTIC",
        "description": "A private member that nothing in its project uses (IDE0051), or that is assigned and never read (IDE0052, CS0414), or a private field never used (CS0169, CA1823), from Roslyn's semantic model of the compiled project. Findings in generated files, designer classes, designer serialization methods, members with a serialization attribute, and members named in markup, configuration or a string in the code are dropped as false alarms (38-UNUSED-CODE-AND-VULNERABILITY-ANALYSIS.md Part D).",
        "extractor": "UnusedCodeAndVulnerabilityAnalysis",
        "evidence_kind": "FILE",
        "value_semantics": "the member, as Namespace.Type.Member(ParameterTypes); one row per member per file, a line per finding. Semantic, then filtered: confidence 0.9."
    },
    {
        "name": "SERIALIZATION_METHOD_WITHOUT_PROPERTY",
        "category": "SOURCE_CONSTRUCT",
        "type": "DIAGNOSTIC",
        "description": "A ShouldSerialize<Name>() method whose type has no property <Name>: it follows the designer's serialization convention, but .NET never calls it, so it is a bug rather than unused code.",
        "extractor": "UnusedCodeAndVulnerabilityAnalysis",
        "evidence_kind": "FILE",
        "value_semantics": "the method, as Namespace.Type.ShouldSerializeName(); one row per method per file."
    },
    {
        "name": "SQL_INJECTION",
        "category": "SOURCE_CONSTRUCT",
        "type": "DIAGNOSTIC",
        "description": "A SQL query built from a value the code does not control: user input reaching SQL (CA3001), or a command whose text is not a constant (CA2100). Reported by code-analysis's security pass, report only (38-UNUSED-CODE-AND-VULNERABILITY-ANALYSIS.md Part E); a finding where the platform already reports something is dropped, not repeated.",
        "extractor": "UnusedCodeAndVulnerabilityAnalysis",
        "evidence_kind": "FILE",
        "value_semantics": "the member the finding is in, as Namespace.Type.Member(ParameterTypes), or null for a page or configuration file; one row per member per file, a line per finding."
    },
    {
        "name": "CROSS_SITE_SCRIPTING",
        "category": "SOURCE_CONSTRUCT",
        "type": "DIAGNOSTIC",
        "description": "User input written to the page without encoding (CA3002). Reported by code-analysis's security pass, report only (38-UNUSED-CODE-AND-VULNERABILITY-ANALYSIS.md Part E); a finding where the platform already reports something is dropped, not repeated.",
        "extractor": "UnusedCodeAndVulnerabilityAnalysis",
        "evidence_kind": "FILE",
        "value_semantics": "the member the finding is in, as Namespace.Type.Member(ParameterTypes), or null for a page or configuration file; one row per member per file, a line per finding."
    },
    {
        "name": "PATH_TRAVERSAL",
        "category": "SOURCE_CONSTRUCT",
        "type": "DIAGNOSTIC",
        "description": "User input used as a file path (CA3003). Reported by code-analysis's security pass, report only (38-UNUSED-CODE-AND-VULNERABILITY-ANALYSIS.md Part E); a finding where the platform already reports something is dropped, not repeated.",
        "extractor": "UnusedCodeAndVulnerabilityAnalysis",
        "evidence_kind": "FILE",
        "value_semantics": "the member the finding is in, as Namespace.Type.Member(ParameterTypes), or null for a page or configuration file; one row per member per file, a line per finding."
    },
    {
        "name": "UNSAFE_XML",
        "category": "SOURCE_CONSTRUCT",
        "type": "DIAGNOSTIC",
        "description": "XML read with DTD processing or an unsafe resolver, or deserialized without a safe reader (CA3075, CA5369). Reported by code-analysis's security pass, report only (38-UNUSED-CODE-AND-VULNERABILITY-ANALYSIS.md Part E); a finding where the platform already reports something is dropped, not repeated.",
        "extractor": "UnusedCodeAndVulnerabilityAnalysis",
        "evidence_kind": "FILE",
        "value_semantics": "the member the finding is in, as Namespace.Type.Member(ParameterTypes), or null for a page or configuration file; one row per member per file, a line per finding."
    },
    {
        "name": "ERROR_DETAILS_EXPOSED",
        "category": "SOURCE_CONSTRUCT",
        "type": "DIAGNOSTIC",
        "description": "Exception details written to the response, where users can read them (CA3004). Reported by code-analysis's security pass, report only (38-UNUSED-CODE-AND-VULNERABILITY-ANALYSIS.md Part E); a finding where the platform already reports something is dropped, not repeated.",
        "extractor": "UnusedCodeAndVulnerabilityAnalysis",
        "evidence_kind": "FILE",
        "value_semantics": "the member the finding is in, as Namespace.Type.Member(ParameterTypes), or null for a page or configuration file; one row per member per file, a line per finding."
    },
    {
        "name": "WEAK_RANDOM",
        "category": "SOURCE_CONSTRUCT",
        "type": "DIAGNOSTIC",
        "description": "System.Random used where randomness may matter for security (CA5394). Reported by code-analysis's security pass, report only (38-UNUSED-CODE-AND-VULNERABILITY-ANALYSIS.md Part E); a finding where the platform already reports something is dropped, not repeated.",
        "extractor": "UnusedCodeAndVulnerabilityAnalysis",
        "evidence_kind": "FILE",
        "value_semantics": "the member the finding is in, as Namespace.Type.Member(ParameterTypes), or null for a page or configuration file; one row per member per file, a line per finding."
    },
    {
        "name": "WEBFORMS_CSRF",
        "category": "SOURCE_CONSTRUCT",
        "type": "DIAGNOSTIC",
        "description": "A Web Forms page that does not set ViewStateUserKey, its protection against cross-site request forgery (CA5368). Reported by code-analysis's security pass, report only (38-UNUSED-CODE-AND-VULNERABILITY-ANALYSIS.md Part E); a finding where the platform already reports something is dropped, not repeated.",
        "extractor": "UnusedCodeAndVulnerabilityAnalysis",
        "evidence_kind": "FILE",
        "value_semantics": "the member the finding is in, as Namespace.Type.Member(ParameterTypes), or null for a page or configuration file; one row per member per file, a line per finding."
    },
    {
        "name": "REQUEST_VALIDATION_DISABLED",
        "category": "SOURCE_CONSTRUCT",
        "type": "DIAGNOSTIC",
        "description": "ASP.NET request validation turned off in a page directive or <pages>, or run in a mode below 4.0 (own checks MPS001-MPS003). Reported by code-analysis's security pass, report only (38-UNUSED-CODE-AND-VULNERABILITY-ANALYSIS.md Part E); a finding where the platform already reports something is dropped, not repeated.",
        "extractor": "UnusedCodeAndVulnerabilityAnalysis",
        "evidence_kind": "FILE",
        "value_semantics": "the member the finding is in, as Namespace.Type.Member(ParameterTypes), or null for a page or configuration file; one row per member per file, a line per finding."
    },
    {
        "name": "VIEWSTATE_UNPROTECTED",
        "category": "SOURCE_CONSTRUCT",
        "type": "DIAGNOSTIC",
        "description": "View state not protected against tampering, or not encrypted, in a Web Forms project (own checks MPS004, MPS005). Reported by code-analysis's security pass, report only (38-UNUSED-CODE-AND-VULNERABILITY-ANALYSIS.md Part E); a finding where the platform already reports something is dropped, not repeated.",
        "extractor": "UnusedCodeAndVulnerabilityAnalysis",
        "evidence_kind": "FILE",
        "value_semantics": "the member the finding is in, as Namespace.Type.Member(ParameterTypes), or null for a page or configuration file; one row per member per file, a line per finding."
    },
    {
        "name": "DEBUG_ENABLED",
        "category": "SOURCE_CONSTRUCT",
        "type": "DIAGNOSTIC",
        "description": "Debugging turned on: <compilation debug=\"true\"> in web.config, or Debug=\"true\" in a page directive (own checks MPS006, MPS007). Reported by code-analysis's security pass, report only (38-UNUSED-CODE-AND-VULNERABILITY-ANALYSIS.md Part E); a finding where the platform already reports something is dropped, not repeated.",
        "extractor": "UnusedCodeAndVulnerabilityAnalysis",
        "evidence_kind": "FILE",
        "value_semantics": "the member the finding is in, as Namespace.Type.Member(ParameterTypes), or null for a page or configuration file; one row per member per file, a line per finding."
    },
    {
        "name": "HARDCODED_CREDENTIAL_IN_CODE",
        "category": "SOURCE_CONSTRUCT",
        "type": "DIAGNOSTIC",
        "description": "A database connection string with a user name and password written in the code, as outbound-invocation-inventory found it (own check MPS008). The value is never read. Reported by code-analysis's security pass, report only (38-UNUSED-CODE-AND-VULNERABILITY-ANALYSIS.md Part E); a finding where the platform already reports something is dropped, not repeated.",
        "extractor": "UnusedCodeAndVulnerabilityAnalysis",
        "evidence_kind": "FILE",
        "value_semantics": "the member the finding is in, as Namespace.Type.Member(ParameterTypes), or null for a page or configuration file; one row per member per file, a line per finding."
    },
    {
        "name": "UNREFERENCED_PUBLIC_CODE",
        "category": "SOURCE_CONSTRUCT",
        "type": "DIAGNOSTIC",
        "description": "A public method (MPU001) or type (MPU002) that nothing in the repository's solution refers to, from Roslyn's reference search over every project loaded; a type only when neither it nor any of its members is referenced. Overrides, interface implementations, entry points, event handlers, anything with an attribute and types a framework hosts (pages, controllers, services) are never candidates, and Part D's false-alarm filter applies (38-UNUSED-CODE-AND-VULNERABILITY-ANALYSIS.md Part N). No reference found in the solution, not proven unused: code outside the repository, reflection or a framework may still call it, so its evidence is ambiguous. In a library project the finding says so.",
        "extractor": "UnusedCodeAndVulnerabilityAnalysis",
        "evidence_kind": "FILE",
        "value_semantics": "the method, as Namespace.Type.Member(ParameterTypes), or the type, as Namespace.Type; one row per member per file, its evidence spanning the declaration. Semantic, then filtered: confidence 0.9, certainty ambiguous."
    }
]
""")

existing = {signal["name"] for signal in registry["signals"]}
for signal in UNUSED_CODE_AND_VULNERABILITY_SIGNALS:
    assert signal["name"] not in existing, signal["name"]
registry["signals"].extend(UNUSED_CODE_AND_VULNERABILITY_SIGNALS)

out = HERE / "signal-registry-1.19.0.json"
out.write_text(json.dumps(registry, indent=2, ensure_ascii=True) + "\n", encoding="utf-8")
print(f"wrote {out.name}: {len(registry['signals'])} signals")
