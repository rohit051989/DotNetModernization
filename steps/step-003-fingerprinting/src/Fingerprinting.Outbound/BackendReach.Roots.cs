using System.Text.RegularExpressions;
using Fingerprinting.Analysis;
using Microsoft.CodeAnalysis;
using Microsoft.CodeAnalysis.CSharp.Syntax;

namespace Fingerprinting.Outbound;

/// <summary>The WebForms markup outbound-invocation-inventory loads with each project (.aspx, .ascx, .master), so the
/// backend reach can walk the event handlers a page's markup names.</summary>
public sealed class MarkupFiles : IAuxiliaryFiles
{
    public static MarkupFiles Instance { get; } = new();

    public bool IsCandidate(string path) =>
        path.EndsWith(".aspx", StringComparison.OrdinalIgnoreCase)
        || path.EndsWith(".ascx", StringComparison.OrdinalIgnoreCase)
        || path.EndsWith(".master", StringComparison.OrdinalIgnoreCase);

    public bool Keep(string path, string text) => true;
}

/// <summary>Where each operation's walk starts — syntax only.</summary>
public static partial class BackendReach
{
    private const string WebFormsPageKind = "webforms_page";
    private const string HttpHandlerKind = "http_handler";
    private const string MinimalApiKind = "http_minimal_api";

    /// <summary>What runs an HTTP handler or module, in the order looked for.</summary>
    private static readonly string[] HandlerMethods = ["ProcessRequest", "ProcessRequestAsync", "BeginProcessRequest", "Init"];

    [GeneratedRegex(@"<(?<tag>[A-Za-z][\w:.\-]*)(?<attributes>[^>]*)>", RegexOptions.Singleline)]
    private static partial Regex MarkupTag();

    [GeneratedRegex(@"\brunat\s*=\s*[""']?server\b", RegexOptions.IgnoreCase)]
    private static partial Regex RunatServer();

    /// <summary><c>OnClick="Save_Click"</c>, <c>OnSelectedIndexChanged="…"</c> — not <c>OnClientClick</c>, which names script.</summary>
    [GeneratedRegex(@"\b(?<event>On(?!Client)[A-Za-z]\w*)\s*=\s*[""'](?<method>[A-Za-z_]\w*)[""']", RegexOptions.IgnoreCase)]
    private static partial Regex EventAttribute();

    /// <summary>The roots of an entry point's walk, or why there are none to walk.</summary>
    private static (IReadOnlyList<Root> Roots, string? Failure) Roots(InboundEntryPoint entryPoint, TypeIndex index)
    {
        var declarations = HandlerDeclarations(entryPoint, index);
        var type = entryPoint.HandlerType;

        if (entryPoint.HandlerMember is { } member)
        {
            // A minimal API handler written as a lambda: the lambda is the handler, not the method (or top-level
            // statements) it is written in.
            if (entryPoint.Kind == MinimalApiKind && MapLambda(entryPoint, index) is { } lambda)
            {
                return ([new Root(lambda, type, 0, [member])], null);
            }

            var method = declarations.SelectMany(t => t.Syntax.Members.OfType<MethodDeclarationSyntax>())
                .Where(m => m.Identifier.Text == member)
                .OrderBy(m => index.Files[m.SyntaxTree].RelativePath == entryPoint.HandlerFile && Contains(m, entryPoint.HandlerLineStart) ? 0 : 1)
                .FirstOrDefault();
            if (method is not null)
            {
                return ([new Root(method, type, 0, [member])], null);
            }

            // Inherited from a base class of the repository.
            if (MethodsOf(index, type, member, null, null).FirstOrDefault() is { Body: not null } inherited)
            {
                return ([new Root(inherited.Body, inherited.Owner, 0, [member])], null);
            }

            return ([], $"handler method {type}.{member} not found in source");
        }

        if (entryPoint.Kind == WebFormsPageKind)
        {
            return (PageRoots(entryPoint, declarations, index), null);
        }

        if (entryPoint.Kind == HttpHandlerKind)
        {
            foreach (var name in HandlerMethods)
            {
                if (MethodsOf(index, type, name, null, null).FirstOrDefault() is { Body: not null } run)
                {
                    return ([new Root(run.Body, run.Owner, 0, [name])], null);
                }
            }

            return ([], $"{type} has no ProcessRequest or Init in source; its handlers are not walked");
        }

        return ([], "the entry point is a type, not a method; its handlers are not walked");
    }

    /// <summary>The handler type's declarations, looked up across the repository (a handler registered in one project
    /// may be declared in another): every partial declaration in the entry point's project, else in the project whose
    /// file the entry point names, else every declaration of that name.</summary>
    private static List<DeclaredType> HandlerDeclarations(InboundEntryPoint entryPoint, TypeIndex index)
    {
        var all = index.ByName[entryPoint.HandlerType].ToList();
        var inProject = all.Where(t => index.ProjectOf.GetValueOrDefault(t.Syntax.SyntaxTree) == entryPoint.ProjectPath).ToList();
        if (inProject.Count > 0)
        {
            return inProject;
        }

        var atFile = all.FirstOrDefault(t => t.File.RelativePath == entryPoint.HandlerFile);
        return atFile is null
            ? all
            : all.Where(t => index.ProjectOf.GetValueOrDefault(t.Syntax.SyntaxTree) == index.ProjectOf.GetValueOrDefault(atFile.Syntax.SyntaxTree)).ToList();
    }

    /// <summary>The lambda passed to <c>Map*</c> that starts on the entry point's line, as entry-point-inventory records
    /// it (after its attributes).</summary>
    private static LambdaExpressionSyntax? MapLambda(InboundEntryPoint entryPoint, TypeIndex index) =>
        index.FileByPath.TryGetValue(entryPoint.HandlerFile, out var file)
            ? file.Root.DescendantNodes().OfType<LambdaExpressionSyntax>().FirstOrDefault(lambda =>
                lambda.Parent is ArgumentSyntax { Parent.Parent: InvocationExpressionSyntax call }
                && SyntaxHelpers.InvokedName(call)?.StartsWith("Map", StringComparison.Ordinal) == true
                && SyntaxHelpers.Lines(lambda, lambda.AttributeLists.Count > 0 ? lambda.AttributeLists.Last().Span.End : null).Start == entryPoint.HandlerLineStart)
            : null;

    /// <summary>A WebForms page's operation: what ASP.NET runs on a request — its <c>Page_*</c> methods (wired by name)
    /// and <c>On*</c> methods (overrides of the page's events), its own and its in-repository base pages', and the event
    /// handlers its markup names on server controls (<c>OnClick="Save_Click"</c>). Each is one call from the page
    /// (depth 1, <c>via</c> the page then the method), so the page stays the root of its flow.</summary>
    private static List<Root> PageRoots(InboundEntryPoint entryPoint, List<DeclaredType> declarations, TypeIndex index)
    {
        var page = entryPoint.HandlerType;
        var roots = new List<Root>();
        var seen = new HashSet<SyntaxNode>();
        void Add(string owner, SyntaxNode method, string name)
        {
            if (seen.Add(method))
            {
                roots.Add(new Root(method, owner, 1, [page, owner == page ? name : $"{owner}.{name}"]));
            }
        }

        // The page, then its base pages, nearest first.
        var chain = new List<(string Owner, List<DeclaredType> Types)> { (page, declarations) };
        var visitedTypes = new HashSet<string>(StringComparer.Ordinal) { page };
        while (chain[^1].Types.SelectMany(t => t.BaseNames).FirstOrDefault(b => !visitedTypes.Contains(b) && index.ByName[b].Any(d => !d.IsInterface)) is { } baseName)
        {
            visitedTypes.Add(baseName);
            chain.Add((baseName, index.ByName[baseName].ToList()));
        }

        foreach (var (owner, types) in chain)
        {
            var methods = types.SelectMany(t => t.Syntax.Members.OfType<MethodDeclarationSyntax>())
                .Where(m => (m.Body is not null || m.ExpressionBody is not null) && IsPageEvent(m.Identifier.Text))
                .OrderBy(m => index.Files[m.SyntaxTree].RelativePath, StringComparer.Ordinal).ThenBy(m => m.SpanStart);
            foreach (var method in methods)
            {
                Add(owner, method, method.Identifier.Text);
            }
        }

        foreach (var handler in MarkupHandlers(declarations, index))
        {
            foreach (var (owner, body) in MethodsOf(index, page, handler, null, null))
            {
                Add(owner, body, handler);
            }
        }

        return roots;
    }

    private static bool IsPageEvent(string name) =>
        name.StartsWith("Page_", StringComparison.Ordinal)
        || (name.Length > 2 && name.StartsWith("On", StringComparison.Ordinal) && char.IsUpper(name[2]));

    /// <summary>The methods the page's markup names as event handlers on its server controls, in markup order.</summary>
    private static List<string> MarkupHandlers(List<DeclaredType> declarations, TypeIndex index)
    {
        var handlers = new List<string>();
        var markupPaths = declarations.Select(t => t.File.RelativePath)
            .Where(p => p.EndsWith(".aspx.cs", StringComparison.OrdinalIgnoreCase) || p.EndsWith(".ascx.cs", StringComparison.OrdinalIgnoreCase)
                        || p.EndsWith(".master.cs", StringComparison.OrdinalIgnoreCase))
            .Select(p => p[..^".cs".Length])
            .Distinct(StringComparer.OrdinalIgnoreCase)
            .OrderBy(p => p, StringComparer.Ordinal);
        foreach (var path in markupPaths)
        {
            if (!index.Markup.TryGetValue(path, out var markup))
            {
                continue;
            }

            foreach (Match tag in MarkupTag().Matches(markup))
            {
                var attributes = tag.Groups["attributes"].Value;
                if (!RunatServer().IsMatch(attributes))
                {
                    continue;
                }

                foreach (Match attribute in EventAttribute().Matches(attributes))
                {
                    var method = attribute.Groups["method"].Value;
                    if (!handlers.Contains(method, StringComparer.Ordinal))
                    {
                        handlers.Add(method);
                    }
                }
            }
        }

        return handlers;
    }
}
