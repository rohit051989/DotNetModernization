namespace Fingerprinting.Domain;

/// <summary>
/// The sixteen fingerprint categories from application-fingerprinting-v1.md
/// section 19, SCREAMING_SNAKE_CASE per 21-APPLICATION-FINGERPRINTING.md Part D.
/// Mirrors the SIGNAL_CATEGORY tuple in backend/app/models.py — keep both in
/// sync; renaming either without the other breaks DB writes.
/// </summary>
public static class SignalCategories
{
    public const string ProjectMetadata = "PROJECT_METADATA";
    public const string FrameworkReference = "FRAMEWORK_REFERENCE";
    public const string PackageDependency = "PACKAGE_DEPENDENCY";
    public const string SourceConstruct = "SOURCE_CONSTRUCT";
    public const string FileIndicator = "FILE_INDICATOR";
    public const string ConfigurationIndicator = "CONFIGURATION_INDICATOR";
    public const string EntryPoint = "ENTRY_POINT";
    public const string EndpointIndicator = "ENDPOINT_INDICATOR";
    public const string ExecutionIndicator = "EXECUTION_INDICATOR";
    public const string HostingIndicator = "HOSTING_INDICATOR";
    public const string UiIndicator = "UI_INDICATOR";
    public const string DataAccessIndicator = "DATA_ACCESS_INDICATOR";
    public const string MessagingIndicator = "MESSAGING_INDICATOR";
    public const string SchedulingIndicator = "SCHEDULING_INDICATOR";
    public const string DeploymentIndicator = "DEPLOYMENT_INDICATOR";
    public const string TestingIndicator = "TESTING_INDICATOR";
}

/// <summary>
/// The <c>fingerprint_signals.signal_type</c> values from
/// 21-APPLICATION-FINGERPRINTING.md Part D "Signal types". Mirrors the
/// SIGNAL_TYPE tuple in backend/app/models.py — keep both in sync.
/// <see cref="ApiInvocation"/> and <see cref="Literal"/> are part of the
/// application-fingerprint@1.2.0 contract: no extractor emits them yet, and
/// an artifact containing either must declare artifactVersion 1.2.0.
/// </summary>
public static class SignalTypes
{
    public const string Attribute = "ATTRIBUTE";
    public const string BaseClass = "BASE_CLASS";
    public const string FilePresence = "FILE_PRESENCE";
    public const string Invocation = "INVOCATION";
    public const string ConfigElement = "CONFIG_ELEMENT";
    public const string Package = "PACKAGE";
    public const string Assembly = "ASSEMBLY";
    public const string Namespace = "NAMESPACE";
    public const string Route = "ROUTE";
    public const string EntryPoint = "ENTRY_POINT";

    /// <summary>Use of one specific member, e.g. <c>DateTime.Now</c>,
    /// <c>Encoding.Default</c>. Signal <c>value</c> is the fully qualified
    /// member; each evidence entry is a line span.</summary>
    public const string ApiInvocation = "API_INVOCATION";

    /// <summary>A source or configuration value matching the signal's
    /// pattern, e.g. a Windows path. Signal <c>value</c> is the matched
    /// value; each evidence entry also carries <c>matchedValue</c>.</summary>
    public const string Literal = "LITERAL";

    /// <summary>A finding of a compiler or analyzer rule over the compiled code (code-analysis,
    /// 38-UNUSED-CODE-AND-VULNERABILITY-ANALYSIS.md): signal <c>value</c> is the member it is about; each evidence entry is its line.</summary>
    public const string Diagnostic = "DIAGNOSTIC";
}

/// <summary>
/// What kind of filesystem entry a signal's <see cref="Signal.SourcePath"/>
/// names — from the signal registry's <c>evidence_kind</c> field
/// (25-STANDARDS-AND-VIEWPOINTS.md Part A3 addendum). The registry is the
/// single source of truth per signal name; <see cref="Signal.EvidenceKind"/>
/// is stamped from it once, centrally, so every consumer of the native
/// artifact — the SARIF builder, step 4's evidence links, a future "open
/// source" UI — can tell a directory from a file without re-deriving it from
/// the signal name.
/// </summary>
public static class SignalEvidenceKinds
{
    /// <summary>SourcePath names a file — safe to use as a SARIF
    /// physicalLocation or any other "open this" reference.</summary>
    public const string File = "FILE";

    /// <summary>SourcePath names a directory — a structural observation
    /// (e.g. a Controllers/ folder exists), not a location within an
    /// artifact. Never emit a physicalLocation for one of these.</summary>
    public const string Folder = "FOLDER";

    /// <summary>The signal carries no navigable filesystem location at
    /// all (SourcePath is null, or is a project/repository-level fact).</summary>
    public const string None = "NONE";
}

/// <summary>
/// The nine evidence source types from application-fingerprinting-v1.md
/// section 18.
/// </summary>
public static class EvidenceSourceTypes
{
    public const string ProjectFile = "PROJECT_FILE";
    public const string SourceCode = "SOURCE_CODE";
    public const string Configuration = "CONFIGURATION";
    public const string FileStructure = "FILE_STRUCTURE";
    public const string PackageReference = "PACKAGE_REFERENCE";
    public const string AssemblyReference = "ASSEMBLY_REFERENCE";
    public const string Pipeline = "PIPELINE";
    public const string DeploymentScript = "DEPLOYMENT_SCRIPT";
    public const string SolutionMetadata = "SOLUTION_METADATA";
}
