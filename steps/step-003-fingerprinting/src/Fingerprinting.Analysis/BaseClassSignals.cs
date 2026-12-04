namespace Fingerprinting.Analysis;

/// <summary>
/// The base-class rules of <c>application-fingerprinting</c>'s InheritanceExtractor: the rightmost identifier of a
/// type's base list, as written, and the signal it raises. Shared so that another step reading the same construct
/// (<c>outbound-invocation-inventory</c>'s backend reach, finding a data context) uses the very rule the catalog's
/// items are detected by, not a second one of its own.
/// </summary>
public static class BaseClassSignals
{
    /// <summary>LINQ to SQL's context: the signal the linq-to-sql-usage catalog item matches.</summary>
    public const string DataContext = "DATACONTEXT_BASE_CLASS";

    /// <summary>Entity Framework Core's and EF6's context.</summary>
    public const string DbContext = "DB_CONTEXT_BASE_CLASS";

    public static IReadOnlyDictionary<string, string> Rules { get; } =
        new Dictionary<string, string>(StringComparer.Ordinal)
        {
            ["Page"] = "PAGE_BASE_CLASS",
            ["UserControl"] = "USER_CONTROL_BASE_CLASS",
            ["Controller"] = "CONTROLLER_BASE_CLASS",
            ["ApiController"] = "API_CONTROLLER_BASE_CLASS",
            ["ControllerBase"] = "CONTROLLER_BASE_BASE_CLASS",
            ["ServiceBase"] = "SERVICE_BASE_BASE_CLASS",
            ["BackgroundService"] = "BACKGROUND_SERVICE_BASE_CLASS",
            ["IHostedService"] = "IHOSTED_SERVICE_BASE_CLASS",
            ["DbContext"] = DbContext,
            ["MasterPage"] = "MASTER_PAGE_BASE_CLASS",
            ["IHttpHandler"] = "IHTTP_HANDLER_BASE_CLASS",
            ["IHttpModule"] = "IHTTP_MODULE_BASE_CLASS",
            // Registry 1.17.0: LINQ to SQL's context, which has no implementation on the target framework.
            ["DataContext"] = DataContext,
        };

    /// <summary>The base names that raise <paramref name="signal"/>.</summary>
    public static IReadOnlyList<string> BasesFor(string signal) =>
        Rules.Where(r => r.Value == signal).Select(r => r.Key).OrderBy(k => k, StringComparer.Ordinal).ToList();
}
