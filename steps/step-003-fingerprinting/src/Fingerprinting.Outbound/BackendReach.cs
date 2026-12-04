using Fingerprinting.Analysis;
using Microsoft.CodeAnalysis;
using Microsoft.CodeAnalysis.CSharp;
using Microsoft.CodeAnalysis.CSharp.Syntax;
using static Fingerprinting.Outbound.DetectionSupport;

namespace Fingerprinting.Outbound;

/// <summary>An entry-point-inventory entry point as outbound-invocation-inventory reads it (1.3.0): its id and
/// where its handler is.</summary>
public sealed record InboundEntryPoint(
    string EntryPointId, string ProjectPath, string Kind, string HandlerType, string? HandlerMember, string HandlerFile, int HandlerLineStart);

/// <summary>
/// Which outbound call sites each inbound entry point reaches (1.3.0) —
/// syntax only. Directly, when the call sits in the entry point's own
/// method; or through the methods it calls, in the same class or in another
/// class of the repository (by the receiver's declared type, or
/// <c>Type.Method()</c>), up to a depth limit (<see cref="DefaultMaxDepth"/>
/// unless the step is configured otherwise). A call on an interface or
/// abstract type goes to the classes listing it as a base: those the
/// project constructs or registers when there are several and some are,
/// else every one. An overload is matched by its number of arguments. An
/// event subscription (<c>x += Method</c>, <c>x += new EventHandler(Method)</c>)
/// is followed as a call.
/// For each call: the depth, the methods walked (<c>Method</c> in the same
/// class, <c>Type.Method</c> across classes), and whether it is conditional
/// or inside a loop, read from the code between the entry point and the
/// call. A path deeper than the limit is recorded as an unfollowed path —
/// never guessed; a receiver whose type is not declared in the repository
/// is not followed.
/// The walk starts at the handler method, wherever in the repository its type is declared; at the lambda passed to
/// <c>Map*</c> for a minimal API handler written as one; at a WebForms page's <c>Page_*</c> and <c>On*</c> methods and
/// the event handlers its markup names; and at an HTTP handler's <c>ProcessRequest</c> or a module's <c>Init</c>.
/// </summary>
public static partial class BackendReach
{
    /// <summary>How many calls deep the walk follows when the step is not configured otherwise (the
    /// <c>backend_reach_max_depth</c> setting, BACKEND_REACH_MAX_DEPTH).</summary>
    public const int DefaultMaxDepth = 12;

    /// <summary>The most methods recorded in one operation's walked tree (the UI draws at most as many).</summary>
    public const int MaxFlowEdges = 40;

    public const string Yes = "yes";
    public const string No = "no";
    public const string Unresolved = "unresolved";

    private sealed record Site(string InvocationId, string Mechanism, string? Operation, CallSite CallSite);

    /// <summary>A method, local function or lambda to walk; <paramref name="Owner"/> is the class it belongs to.</summary>
    private sealed record Step(
        SyntaxNode Body, string Owner, int Depth, IReadOnlyList<string> Via, IReadOnlyList<string> Context, bool Conditional, bool InLoop);

    /// <summary>Where an operation's walk starts.</summary>
    private sealed record Root(SyntaxNode Body, string Owner, int Depth, IReadOnlyList<string> Via);

    /// <summary>Every project's types and files, indexed once.</summary>
    private sealed class TypeIndex
    {
        private readonly Dictionary<string, ProjectSource> _projects = new(StringComparer.Ordinal);
        private readonly Dictionary<string, HashSet<string>> _built = new(StringComparer.Ordinal);

        public TypeIndex(IReadOnlyList<ProjectSource> sources)
        {
            var types = sources.SelectMany(s => s.Types).ToList();
            ByName = types.ToLookup(t => t.Name, StringComparer.Ordinal);
            // An interface or abstract type → the types listing it as a base.
            ByBase = types.SelectMany(t => t.BaseNames.Select(b => (Base: b, Type: t))).ToLookup(p => p.Base, p => p.Type, StringComparer.Ordinal);
            foreach (var source in sources)
            {
                _projects.TryAdd(source.ProjectPath, source);
                foreach (var file in source.Files)
                {
                    if (Files.TryAdd(file.Root.SyntaxTree, file))
                    {
                        ProjectOf[file.Root.SyntaxTree] = source.ProjectPath;
                        FileByPath.TryAdd(file.RelativePath, file);
                    }
                }

                foreach (var (path, text) in source.AuxiliaryFiles)
                {
                    Markup.TryAdd(path, text);
                }
            }
        }

        public ILookup<string, DeclaredType> ByName { get; }

        public ILookup<string, DeclaredType> ByBase { get; }

        public Dictionary<SyntaxTree, ParsedFile> Files { get; } = [];

        /// <summary>The project path each file was loaded with.</summary>
        public Dictionary<SyntaxTree, string> ProjectOf { get; } = [];

        public Dictionary<string, ParsedFile> FileByPath { get; } = new(StringComparer.Ordinal);

        /// <summary>WebForms markup (.aspx, .ascx, .master) by repository-relative path.</summary>
        public Dictionary<string, string> Markup { get; } = new(StringComparer.OrdinalIgnoreCase);

        /// <summary>The types a project constructs (<c>new T(…)</c>) or registers (a type argument of a call:
        /// <c>AddScoped&lt;IOrders, SqlOrders&gt;()</c>, <c>Bind&lt;IOrders&gt;().To&lt;SqlOrders&gt;()</c>; <c>typeof(T)</c>),
        /// by simple name. Built once per project, on first use; generated code left out.</summary>
        public IReadOnlySet<string> Built(string projectPath)
        {
            if (_built.TryGetValue(projectPath, out var built))
            {
                return built;
            }

            built = new HashSet<string>(StringComparer.Ordinal);
            foreach (var file in _projects.TryGetValue(projectPath, out var source) ? source.Files.Where(f => !f.IsGenerated) : [])
            {
                foreach (var node in file.Root.DescendantNodes())
                {
                    switch (node)
                    {
                        case ObjectCreationExpressionSyntax creation when SyntaxHelpers.RightmostTypeName(creation.Type) is { } created:
                            built.Add(created);
                            break;
                        case TypeOfExpressionSyntax typeOf when SyntaxHelpers.RightmostTypeName(typeOf.Type) is { } named:
                            built.Add(named);
                            break;
                        case GenericNameSyntax generic when generic.Parent is InvocationExpressionSyntax
                                                            || generic.Parent is MemberAccessExpressionSyntax { Parent: InvocationExpressionSyntax } access && access.Name == generic:
                            foreach (var argument in generic.TypeArgumentList.Arguments)
                            {
                                if (SyntaxHelpers.RightmostTypeName(argument) is { } registered)
                                {
                                    built.Add(registered);
                                }
                            }

                            break;
                    }
                }
            }

            _built[projectPath] = built;
            return built;
        }
    }

    /// <summary>The implementations a walk prefers when a call on an interface or abstract type has several: those
    /// constructed or registered in the entry point's project or in the caller's.</summary>
    private sealed record Preference(TypeIndex Index, string EntryProject, string? CallerProject)
    {
        public bool Prefers(string type) =>
            Index.Built(EntryProject).Contains(type) || (CallerProject is not null && Index.Built(CallerProject).Contains(type));
    }

    /// <summary>By project path, each entry point's reach, following calls up to <paramref name="maxDepth"/> deep.</summary>
    public static IReadOnlyDictionary<string, IReadOnlyList<EntryPointBackend>> Build(
        IReadOnlyList<ProjectSource> sources, IReadOnlyList<Invocation> invocations, IReadOnlyList<InboundEntryPoint> entryPoints,
        int maxDepth = DefaultMaxDepth)
    {
        var index = new TypeIndex(sources);
        var sites = Sites(invocations, sources, index);

        var result = new Dictionary<string, IReadOnlyList<EntryPointBackend>>(StringComparer.Ordinal);
        foreach (var group in entryPoints.GroupBy(e => e.ProjectPath, StringComparer.Ordinal))
        {
            if (sources.All(s => s.ProjectPath != group.Key))
            {
                continue;   // a project outbound-invocation-inventory did not load (skipped, failed)
            }

            result[group.Key] = group
                .OrderBy(e => e.EntryPointId, StringComparer.Ordinal)
                .Select(e => Reach(e, index, sites, Math.Max(1, maxDepth)))
                .ToList();
        }

        return result;
    }

    private static Dictionary<string, List<Site>> Sites(IReadOnlyList<Invocation> invocations, IReadOnlyList<ProjectSource> sources, TypeIndex index)
    {
        var sites = new List<Site>();
        var used = invocations.Where(i => i.Usage == Usages.Used).ToList();
        foreach (var invocation in used)
        {
            var operations = invocation.Operations.Where(o => o.Resolution != Resolutions.Unresolved).ToList();
            if (operations.Count > 0)
            {
                sites.AddRange(operations.Select(o => new Site(invocation.InvocationId, invocation.Mechanism, Label(o), o.CallSite)));
            }
            else
            {
                sites.AddRange(invocation.CallSites.Select(c => new Site(invocation.InvocationId, invocation.Mechanism, null, c)));
            }
        }

        // Where a database or an HTTP client is used, not only where it is configured; after the recorded sites, so
        // a call both record keeps the recorded label.
        sites.AddRange(UseSites(used, sources, index));

        return sites.GroupBy(s => s.CallSite.FilePath, StringComparer.Ordinal).ToDictionary(g => g.Key, g => g.ToList(), StringComparer.Ordinal);
    }

    private static string? Label(InvokedOperation operation) =>
        operation.Operation ?? (operation.Path is null ? null : $"{operation.Verb ?? "?"} {operation.Path}");

    private static EntryPointBackend Reach(
        InboundEntryPoint entryPoint, TypeIndex index, IReadOnlyDictionary<string, List<Site>> sites, int maxDepth)
    {
        var (roots, failure) = Roots(entryPoint, index);
        if (failure is not null)
        {
            return new EntryPointBackend
            {
                EntryPointId = entryPoint.EntryPointId,
                Status = Unresolved,
                Unresolved = [new UnfollowedPath { Reason = failure, CallSite = CallSiteAt(entryPoint.HandlerFile, entryPoint.HandlerLineStart) }],
            };
        }

        var calls = new Dictionary<(string, string, int), BackendCall>();
        var unfollowed = new Dictionary<(string, string, int), UnfollowedPath>();
        var visited = new HashSet<SyntaxNode>();
        var flow = new List<FlowEdge>();
        var flowTruncated = false;
        var queue = new Queue<Step>();
        foreach (var root in roots)
        {
            queue.Enqueue(new Step(root.Body, root.Owner, root.Depth, root.Via, [], false, false));
        }

        while (queue.Count > 0)
        {
            var step = queue.Dequeue();
            if (!visited.Add(step.Body))
            {
                continue;
            }

            // The walked method tree (shortest path to each method), whether or not it reaches a call site. The
            // handler itself is the root and is not an edge.
            if (step.Depth > 0)
            {
                if (flow.Count < MaxFlowEdges)
                {
                    flow.Add(new FlowEdge { Via = step.Via, Depth = step.Depth });
                }
                else
                {
                    flowTruncated = true;
                }
            }

            var file = index.Files[step.Body.SyntaxTree];
            foreach (var site in sites.GetValueOrDefault(file.RelativePath) ?? [])
            {
                if (!Contains(step.Body, site.CallSite.LineStart))
                {
                    continue;
                }

                var node = NodeAt(step.Body, site.CallSite.LineStart);
                var (context, conditional, inLoop) = Context(node, step.Body);
                var key = (site.InvocationId, site.CallSite.FilePath, site.CallSite.LineStart);
                calls.TryAdd(key, new BackendCall
                {
                    InvocationId = site.InvocationId,
                    Mechanism = site.Mechanism,
                    Operation = site.Operation,
                    CallSite = site.CallSite,
                    Depth = step.Depth,
                    Via = step.Via,
                    Conditional = step.Conditional || conditional,
                    InLoop = step.InLoop || inLoop,
                    Context = [.. step.Context, .. context],
                });
            }

            var preference = new Preference(index, entryPoint.ProjectPath, index.ProjectOf.GetValueOrDefault(step.Body.SyntaxTree));
            foreach (var (name, receiver, arguments, at) in Calls(step.Body))
            {
                // This class (no receiver, or this), else Type.Method(), or a field, parameter or local of a declared type.
                var typeName = receiver is null or ThisExpressionSyntax
                    ? step.Owner
                    : ReceiverType(receiver)
                      ?? (receiver is IdentifierNameSyntax id && index.ByName.Contains(id.Identifier.Text) ? id.Identifier.Text : null);
                if (typeName is null)
                {
                    continue;
                }

                var targets = MethodsOf(index, typeName, name, arguments, preference);
                if (targets.Count == 0 && receiver is null)
                {
                    targets = LocalFunctions(step.Body, name, arguments).Select(f => (step.Owner, (SyntaxNode)f)).ToList();
                }

                foreach (var (owner, target) in targets.Where(t => !visited.Contains(t.Body)))
                {
                    var hop = owner == step.Owner ? name : $"{owner}.{name}";
                    if (step.Depth + 1 > maxDepth)
                    {
                        var where = CallSiteOf(file, at);
                        unfollowed.TryAdd((hop, where.FilePath, where.LineStart), new UnfollowedPath
                        {
                            Reason = $"{hop}: more than {maxDepth} calls deep from {entryPoint.HandlerType}; not followed",
                            CallSite = where,
                        });
                        continue;
                    }

                    var (context, conditional, inLoop) = Context(at, step.Body);
                    queue.Enqueue(new Step(target, owner, step.Depth + 1, [.. step.Via, hop], [.. step.Context, .. context],
                        step.Conditional || conditional, step.InLoop || inLoop));
                }
            }
        }

        var orderedCalls = calls.Values
            .OrderBy(c => c.CallSite.FilePath, StringComparer.Ordinal).ThenBy(c => c.CallSite.LineStart)
            .ThenBy(c => c.InvocationId, StringComparer.Ordinal).ToList();
        var orderedUnfollowed = unfollowed.Values
            .OrderBy(u => u.CallSite.FilePath, StringComparer.Ordinal).ThenBy(u => u.CallSite.LineStart)
            .ThenBy(u => u.Reason, StringComparer.Ordinal).ToList();
        return new EntryPointBackend
        {
            EntryPointId = entryPoint.EntryPointId,
            Status = orderedCalls.Count > 0 ? Yes : orderedUnfollowed.Count > 0 ? Unresolved : No,
            Calls = orderedCalls,
            Unresolved = orderedUnfollowed,
            Flow = flow,
            FlowTruncated = flowTruncated,
        };
    }

    /// <summary>What a body calls: each invocation, with its number of arguments, and each event subscription
    /// (<c>x += Method</c>, <c>x += this.Method</c>, <c>x += new EventHandler(Method)</c>), whose arguments the code does
    /// not show.</summary>
    private static IEnumerable<(string Name, ExpressionSyntax? Receiver, int? Arguments, SyntaxNode At)> Calls(SyntaxNode body)
    {
        foreach (var node in body.DescendantNodes())
        {
            switch (node)
            {
                case InvocationExpressionSyntax invocation when SyntaxHelpers.InvokedName(invocation) is { } name:
                    yield return (name, SyntaxHelpers.Receiver(invocation), invocation.ArgumentList.Arguments.Count, invocation);
                    break;
                case AssignmentExpressionSyntax subscription when subscription.IsKind(SyntaxKind.AddAssignmentExpression)
                                                                  && MethodGroup(subscription.Right) is { } group:
                    yield return (group.Name, group.Receiver, null, subscription);
                    break;
            }
        }
    }

    /// <summary>A method named as a value: <c>Method</c>, <c>this.Method</c>, <c>Type.Method</c>, or the one argument of a
    /// delegate's construction, <c>new EventHandler(Method)</c>.</summary>
    private static (string Name, ExpressionSyntax? Receiver)? MethodGroup(ExpressionSyntax expression) => expression switch
    {
        IdentifierNameSyntax id => (id.Identifier.Text, null),
        MemberAccessExpressionSyntax { Name: IdentifierNameSyntax name } member => (name.Identifier.Text, member.Expression),
        ObjectCreationExpressionSyntax { ArgumentList.Arguments: [var only] } => MethodGroup(only.Expression),
        _ => null,
    };

    /// <summary>A local function of the top-level statements <paramref name="body"/> is written in, when it is.</summary>
    private static IEnumerable<LocalFunctionStatementSyntax> LocalFunctions(SyntaxNode body, string name, int? arguments) =>
        body.SyntaxTree.GetRoot() is CompilationUnitSyntax unit && body.Ancestors().OfType<GlobalStatementSyntax>().Any()
            ? unit.Members.OfType<GlobalStatementSyntax>().Select(g => g.Statement).OfType<LocalFunctionStatementSyntax>()
                .Where(f => f.Identifier.Text == name && (f.Body is not null || f.ExpressionBody is not null) && Accepts(f.ParameterList, arguments))
            : [];

    /// <summary>The methods a call to <paramref name="typeName"/>.<paramref name="name"/> with <paramref name="arguments"/>
    /// arguments can run, with the class each belongs to: the type's own overloads taking that many (every partial
    /// declaration), else an in-repository base class's; and, for an interface or abstract type, those of the classes
    /// listing it as a base — when there are several, only those the project constructs or registers, if any.</summary>
    private static List<(string Owner, SyntaxNode Body)> MethodsOf(TypeIndex index, string typeName, string name, int? arguments, Preference? preference)
    {
        var found = new List<(string, SyntaxNode)>();
        Collect(index, typeName, name, arguments, preference, found, new HashSet<string>(StringComparer.Ordinal));
        return found;
    }

    private static void Collect(
        TypeIndex index, string typeName, string name, int? arguments, Preference? preference, List<(string Owner, SyntaxNode Body)> found, HashSet<string> seen)
    {
        if (!seen.Add(typeName))
        {
            return;
        }

        var declarations = index.ByName[typeName].ToList();
        var own = declarations.SelectMany(t => t.Syntax.Members.OfType<MethodDeclarationSyntax>())
            .Where(m => m.Identifier.Text == name && (m.Body is not null || m.ExpressionBody is not null) && Accepts(m.ParameterList, arguments)).ToList();
        found.AddRange(own.Select(m => (typeName, (SyntaxNode)m)));

        if (own.Count == 0)
        {
            foreach (var baseName in declarations.SelectMany(t => t.BaseNames).Distinct(StringComparer.Ordinal))
            {
                if (index.ByName[baseName].Any(b => !b.IsInterface))
                {
                    Collect(index, baseName, name, arguments, preference, found, seen);
                }
            }
        }

        if (declarations.Any(t => t.IsInterface || t.IsAbstract))
        {
            var implementations = index.ByBase[typeName].Where(t => !t.IsInterface).Select(t => t.Name).Distinct(StringComparer.Ordinal).ToList();
            if (implementations.Count > 1 && preference is not null)
            {
                var built = implementations.Where(preference.Prefers).ToList();
                if (built.Count > 0)
                {
                    implementations = built;
                }
            }

            foreach (var implementation in implementations)
            {
                Collect(index, implementation, name, arguments, preference, found, seen);
            }
        }
    }

    /// <summary>Whether a method with these parameters takes <paramref name="arguments"/> arguments: no fewer than it
    /// requires, no more than it has unless one is <c>params</c>. An extension method called on its receiver takes one
    /// fewer. Unknown (a method group): any.</summary>
    private static bool Accepts(ParameterListSyntax parameterList, int? arguments)
    {
        if (arguments is not { } count)
        {
            return true;
        }

        var parameters = parameterList.Parameters;
        var hasParams = parameters.Any(p => p.Modifiers.Any(m => m.IsKind(SyntaxKind.ParamsKeyword)));
        var extension = parameters.Count > 0 && parameters[0].Modifiers.Any(m => m.IsKind(SyntaxKind.ThisKeyword));
        var required = parameters.Count(p => p.Default is null && !p.Modifiers.Any(m => m.IsKind(SyntaxKind.ParamsKeyword)));
        var least = extension ? required - 1 : required;
        var most = hasParams ? int.MaxValue : parameters.Count;
        return count >= least && count <= most;
    }

    // ---------- syntax ----------

    private static bool Contains(SyntaxNode node, int line)
    {
        var (start, end) = SyntaxHelpers.Lines(node);
        return line >= start && line <= end;
    }

    /// <summary>The call on <paramref name="line"/>: the outermost invocation
    /// or creation starting there, else any node on the line.</summary>
    private static SyntaxNode NodeAt(SyntaxNode method, int line) =>
        method.DescendantNodes()
            .Where(n => n is InvocationExpressionSyntax or ObjectCreationExpressionSyntax && SyntaxHelpers.Lines(n).Start == line)
            .OrderBy(n => n.SpanStart).FirstOrDefault()
        ?? method.DescendantNodes().Where(n => SyntaxHelpers.Lines(n).Start == line).OrderBy(n => n.SpanStart).FirstOrDefault()
        ?? method;

    private static readonly HashSet<string> LoopingMethods = new(StringComparer.Ordinal)
    {
        "ForEach", "Select", "SelectMany", "Where", "All", "Any", "Aggregate", "ForEachAsync", "Parallel",
    };

    /// <summary>The conditions and loops between <paramref name="root"/> and
    /// <paramref name="node"/>, outermost first, as written: <c>if</c> and
    /// <c>else</c>, <c>switch</c> cases, <c>?:</c>, the right side of
    /// <c>&amp;&amp;</c>/<c>||</c>/<c>??</c>, <c>catch</c>, an earlier
    /// <c>if (…) return</c> in the same block, and <c>for</c>, <c>foreach</c>,
    /// <c>while</c>, <c>do</c> or a lambda passed to <c>ForEach</c>/<c>Select</c>.</summary>
    public static (IReadOnlyList<string> Context, bool Conditional, bool InLoop) Context(SyntaxNode node, SyntaxNode root)
    {
        var context = new List<string>();
        var conditional = false;
        var inLoop = false;
        var child = node;
        foreach (var ancestor in node.Ancestors())
        {
            if (ancestor == root)
            {
                break;
            }

            switch (ancestor)
            {
                case IfStatementSyntax ifStatement when ifStatement.Statement.Span.Contains(child.Span):
                    conditional = true;
                    context.Add($"if ({Text(ifStatement.Condition)})");
                    break;
                case IfStatementSyntax ifStatement when ifStatement.Else?.Span.Contains(child.Span) == true:
                    conditional = true;
                    context.Add($"else of if ({Text(ifStatement.Condition)})");
                    break;
                case SwitchSectionSyntax section:
                    conditional = true;
                    context.Add($"{Text(section.Labels.First())} of a switch");
                    break;
                case SwitchExpressionArmSyntax arm:
                    conditional = true;
                    context.Add($"switch arm {Text(arm.Pattern)}");
                    break;
                case ConditionalExpressionSyntax ternary when ternary.WhenTrue.Span.Contains(child.Span):
                    conditional = true;
                    context.Add($"{Text(ternary.Condition)} ? …");
                    break;
                case ConditionalExpressionSyntax ternary when ternary.WhenFalse.Span.Contains(child.Span):
                    conditional = true;
                    context.Add($"{Text(ternary.Condition)} ? … : (else)");
                    break;
                case BinaryExpressionSyntax binary when binary.Right.Span.Contains(child.Span)
                                                        && binary.Kind() is SyntaxKind.LogicalAndExpression or SyntaxKind.LogicalOrExpression or SyntaxKind.CoalesceExpression:
                    conditional = true;
                    context.Add($"right of {binary.OperatorToken.Text} after {Text(binary.Left)}");
                    break;
                case CatchClauseSyntax catchClause:
                    conditional = true;
                    context.Add(catchClause.Declaration is null ? "in catch" : $"in catch ({Text(catchClause.Declaration.Type)})");
                    break;
                case ForStatementSyntax forStatement:
                    inLoop = true;
                    context.Add($"for ({Text(forStatement.Condition)})");
                    break;
                case ForEachStatementSyntax forEach:
                    inLoop = true;
                    context.Add($"foreach ({forEach.Identifier.Text} in {Text(forEach.Expression)})");
                    break;
                case WhileStatementSyntax whileStatement:
                    inLoop = true;
                    context.Add($"while ({Text(whileStatement.Condition)})");
                    break;
                case DoStatementSyntax doStatement:
                    inLoop = true;
                    context.Add($"do … while ({Text(doStatement.Condition)})");
                    break;
                case LambdaExpressionSyntax lambda when lambda.Parent is ArgumentSyntax { Parent.Parent: InvocationExpressionSyntax call }
                                                       && SyntaxHelpers.InvokedName(call) is { } method && LoopingMethods.Contains(method):
                    inLoop = true;
                    context.Add($"in a lambda passed to {method}");
                    break;
                case BlockSyntax block when child is StatementSyntax statement:
                    // if (…) return; earlier in the same block: only some calls get here.
                    foreach (var guard in block.Statements.TakeWhile(s => s != statement).OfType<IfStatementSyntax>().Where(Exits))
                    {
                        conditional = true;
                        context.Add($"after early return: if ({Text(guard.Condition)})");
                    }

                    break;
            }

            child = ancestor;
        }

        context.Reverse();
        return (context, conditional, inLoop);
    }

    /// <summary>An <c>if</c> without <c>else</c> whose body always leaves:
    /// it ends in <c>return</c> or <c>throw</c>.</summary>
    private static bool Exits(IfStatementSyntax ifStatement) =>
        ifStatement.Else is null && ifStatement.Statement switch
        {
            ReturnStatementSyntax or ThrowStatementSyntax => true,
            BlockSyntax { Statements: [.., ReturnStatementSyntax or ThrowStatementSyntax] } => true,
            _ => false,
        };

    private static string Text(SyntaxNode? node)
    {
        if (node is null)
        {
            return "";
        }

        var text = string.Join(' ', node.ToString().Split((char[]?)null, StringSplitOptions.RemoveEmptyEntries));
        return text.Length > 80 ? text[..77] + "..." : text;
    }
}
