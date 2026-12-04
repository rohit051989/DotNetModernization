using Fingerprinting.Analysis;
using Fingerprinting.EntryPoints;
using Fingerprinting.Outbound;
using Fingerprinting.Outbound.Cli;
using Xunit;

namespace Fingerprinting.Tests;

/// <summary>29-ENTRY-POINT-AND-OUTBOUND-INVENTORIES.md, "Inbound operations → backend calls", scanner 1.9.0: the
/// operations the backend reach left at no or unresolved, one fixture per cause. Each test fails without its fix.</summary>
public class BackendReachGapsTests
{
    private const string Web = "src/Web/Web.csproj";
    private const string Shared = "src/Shared/Shared.csproj";
    private const string Tests = "tests/Web.Tests/Web.Tests.csproj";

    private static Invocation Database(string id, string name, params CallSite[] sites) => new()
    {
        InvocationId = id,
        Mechanism = Mechanisms.Database,
        ProjectPath = Web,
        Endpoint = new Endpoint { Resolution = "partial" },
        Database = new DatabaseDetail { Name = name, Authentication = "unknown" },
        LinuxCompatibility = new LinuxCompatibility { Verdict = "unknown" },
        Confidence = 1,
        CallSites = sites.Length > 0 ? sites : [At("src/Web/Web.config", 3)],
    };

    private static CallSite At(string file, int line) => new() { FilePath = file, LineStart = line, LineEnd = line };

    /// <summary>The 1-based line of the first line of <paramref name="code"/> containing <paramref name="marker"/>.</summary>
    private static int LineOf(string code, string marker) =>
        code.Replace("\r\n", "\n").Split('\n').Select((text, i) => (text, i)).First(l => l.text.Contains(marker, StringComparison.Ordinal)).i + 1;

    private static ProjectSource Project(string path, IReadOnlyDictionary<string, string> files, IReadOnlyList<(string, string)>? markup = null) =>
        ProjectSource.FromText(path, files, null, markup);

    // ---------- 1. LINQ to SQL ----------

    private const string LinqContext = """
        namespace Shop.Data
        {
            public partial class ShopDataContext : System.Data.Linq.DataContext
            {
                private static System.Data.Linq.Mapping.MappingSource mappingSource = new AttributeMappingSource();
                public ShopDataContext() : base(global::Shop.Data.Properties.Settings.Default.ShopConnectionString, mappingSource) { }
                public ShopDataContext(string connection) : base(connection, mappingSource) { }
                public System.Data.Linq.Table<Order> Orders { get { return this.GetTable<Order>(); } }
            }
            public partial class ArchiveDataContext : DataContext
            {
                public ArchiveDataContext(string connection) : base(connection) { }
            }
        }
        """;

    private const string LinqRepository = """
        public class OrdersPage
        {
            public object Load(int id)
            {
                using (var db = new ShopDataContext())
                {
                    return db.Orders.Where(o => o.Id == id).ToList();
                }
            }
            public void Archive()
            {
                var db = new ArchiveDataContext(ConfigurationManager.ConnectionStrings["Archive"].ConnectionString);
                db.ExecuteCommand("UPDATE Orders SET Archived = 1");
                db.SubmitChanges();
            }
        }
        """;

    [Fact]
    public void A_linq_to_sql_DataContext_reaches_the_database_its_designer_constructor_or_connection_string_names()
    {
        var source = Project(Web, new Dictionary<string, string>
        {
            ["src/Web/ShopData.designer.cs"] = LinqContext,
            ["src/Web/OrdersPage.cs"] = LinqRepository,
        });
        EntryPointBackend Reach(string member) => BackendReach.Build([source],
            [Database("db-shop", "Shop.Data.Properties.Settings.ShopConnectionString"), Database("db-archive", "Archive")],
            [new InboundEntryPoint("ep", Web, "wcf_operation", "OrdersPage", member, "src/Web/OrdersPage.cs", 3)])[Web].Single();

        var load = Assert.Single(Reach("Load").Calls);
        Assert.Equal(("db-shop", "Shop.Data.Properties.Settings.ShopConnectionString: Orders"), (load.InvocationId, load.Operation));

        var archive = Assert.Single(Reach("Archive").Calls);
        Assert.Equal(("db-archive", "Archive: ExecuteCommand, SubmitChanges"), (archive.InvocationId, archive.Operation));
    }

    [Fact]
    public void The_data_context_base_is_the_catalogs_linq_to_sql_signal()
    {
        Assert.Equal(["DataContext"], BaseClassSignals.BasesFor(BaseClassSignals.DataContext));
        Assert.Equal("DATACONTEXT_BASE_CLASS", BaseClassSignals.DataContext);
    }

    // ---------- 2. the depth limit ----------

    /// <summary>Step0 calls Step1 … Step10, which holds the call site: 10 calls deep.</summary>
    private static string Chain()
    {
        var methods = Enumerable.Range(0, 10).Select(i => $"    public void Step{i}() {{ Step{i + 1}(); }}");
        return "public class Pipeline\n{\n" + string.Join("\n", methods) + "\n    public void Step10()\n    {\n        Save();\n    }\n    private void Save() { }\n}\n";
    }

    [Fact]
    public void The_depth_limit_defaults_to_12_and_a_path_past_the_configured_limit_stays_unfollowed()
    {
        var code = Chain();
        var source = Project(Web, new Dictionary<string, string> { ["src/Web/Pipeline.cs"] = code });
        var database = Database("db", "Orders", At("src/Web/Pipeline.cs", LineOf(code, "Save();")));
        var entry = new InboundEntryPoint("ep", Web, "wcf_operation", "Pipeline", "Step0", "src/Web/Pipeline.cs", 3);

        var deep = BackendReach.Build([source], [database], [entry])[Web].Single();
        Assert.Equal((BackendReach.Yes, 10), (deep.Status, Assert.Single(deep.Calls).Depth));

        var limited = BackendReach.Build([source], [database], [entry], maxDepth: 8)[Web].Single();
        Assert.Equal(BackendReach.Unresolved, limited.Status);
        Assert.Contains(limited.Unresolved, u => u.Reason.Contains("more than 8 calls deep", StringComparison.Ordinal));

        Assert.Equal(12, BackendReach.DefaultMaxDepth);
        Assert.Equal(12, new OutboundInput(Guid.Empty, "r", "s", [], []).BackendReachMaxDepth);
    }

    [Fact]
    public void The_step_reads_its_depth_limit_from_its_configuration_and_defaults_otherwise()
    {
        static System.Text.Json.JsonElement Json(string text) => System.Text.Json.JsonDocument.Parse(text).RootElement;

        Assert.Equal(20, OutboundInventoryCli.MaxDepth(Json("""{"backend_reach_max_depth": 20}""")));
        Assert.Equal(15, OutboundInventoryCli.MaxDepth(Json("""{"backend_reach_max_depth": "15"}""")));
        Assert.Equal(12, OutboundInventoryCli.MaxDepth(Json("""{"backend_reach_max_depth": 0}""")));
        Assert.Equal(12, OutboundInventoryCli.MaxDepth(Json("{}")));
        Assert.Equal(12, OutboundInventoryCli.MaxDepth(null));
    }

    // ---------- 3. fan-out ----------

    private const string Overloads = """
        public class OrdersController
        {
            private readonly OrderRepository _orders;
            public object Get(int id) => _orders.Load(id);
        }
        public class OrderRepository
        {
            public object Load(int id) => null;
            public object Load(int id, string region)
            {
                return Query(region);
            }
            private object Query(string region) => null;
        }
        """;

    [Fact]
    public void An_overload_is_matched_by_its_number_of_arguments()
    {
        var source = Project(Web, new Dictionary<string, string> { ["src/Web/Orders.cs"] = Overloads });
        var database = Database("db", "Orders", At("src/Web/Orders.cs", LineOf(Overloads, "return Query(region);")));
        var reach = BackendReach.Build([source], [database],
            [new InboundEntryPoint("ep", Web, "http_controller_action", "OrdersController", "Get", "src/Web/Orders.cs", 4)])[Web].Single();

        Assert.Equal(BackendReach.No, reach.Status);
        Assert.Equal([["Get", "OrderRepository.Load"]], reach.Flow.Select(f => f.Via.ToArray()).ToArray());
    }

    private const string Store = """
        public interface IOrderStore { object Get(int id); }
        public class SqlOrderStore : IOrderStore
        {
            public object Get(int id)
            {
                return Read(id);
            }
            private object Read(int id) => null;
        }
        public class OrdersController
        {
            private readonly IOrderStore _store;
            public object Get(int id) => _store.Get(id);
        }
        public static class Registration
        {
            public static void Add(IServiceCollection services) => services.AddScoped<IOrderStore, SqlOrderStore>();
        }
        """;

    private const string FakeStore = """
        public class InMemoryOrderStore : IOrderStore
        {
            public object Get(int id)
            {
                return Seed(id);
            }
            private object Seed(int id) => null;
        }
        """;

    [Fact]
    public void Of_several_implementations_the_one_the_project_registers_is_followed()
    {
        var web = Project(Web, new Dictionary<string, string> { ["src/Web/Store.cs"] = Store });
        var tests = Project(Tests, new Dictionary<string, string> { ["tests/Web.Tests/InMemoryOrderStore.cs"] = FakeStore });
        var invocations = new[]
        {
            Database("db-sql", "Orders", At("src/Web/Store.cs", LineOf(Store, "return Read(id);"))),
            Database("db-fake", "Seed", At("tests/Web.Tests/InMemoryOrderStore.cs", LineOf(FakeStore, "return Seed(id);"))),
        };
        var reach = BackendReach.Build([web, tests], invocations,
            [new InboundEntryPoint("ep", Web, "http_controller_action", "OrdersController", "Get", "src/Web/Store.cs", 13)])[Web].Single();

        var call = Assert.Single(reach.Calls);
        Assert.Equal("db-sql", call.InvocationId);
        Assert.Equal(["Get", "SqlOrderStore.Get"], call.Via);
        Assert.DoesNotContain(reach.Flow, f => f.Via.Contains("InMemoryOrderStore.Get"));
    }

    // ---------- 4. WebForms pages ----------

    private const string PageCode = """
        public partial class OrdersPage : System.Web.UI.Page
        {
            protected void Page_Load(object sender, EventArgs e)
            {
                if (!IsPostBack) { BindGrid(); }
            }
            private void BindGrid()
            {
                LoadOrders();
            }
            protected void Save_Click(object sender, EventArgs e)
            {
                SaveOrder();
            }
            protected void confirmSave() { Delete(); }
            private void LoadOrders() { }
            private void SaveOrder() { }
            private void Delete() { }
        }
        """;

    private const string PageMarkup = """
        <%@ Page Language="C#" CodeBehind="Orders.aspx.cs" Inherits="Shop.OrdersPage" %>
        <asp:Button ID="Save" runat="server" Text="Save" OnClick="Save_Click" OnClientClick="confirmSave" />
        <button onclick="confirmSave">Client only</button>
        """;

    [Fact]
    public void A_webforms_page_is_walked_from_its_page_events_and_the_handlers_its_markup_names()
    {
        var source = Project(Web, new Dictionary<string, string> { ["src/Web/Orders.aspx.cs"] = PageCode }, [("src/Web/Orders.aspx", PageMarkup)]);
        var invocations = new[]
        {
            Database("db-load", "Orders", At("src/Web/Orders.aspx.cs", LineOf(PageCode, "LoadOrders();"))),
            Database("db-save", "Orders", At("src/Web/Orders.aspx.cs", LineOf(PageCode, "SaveOrder();"))),
            Database("db-delete", "Orders", At("src/Web/Orders.aspx.cs", LineOf(PageCode, "Delete(); }"))),
        };
        var reach = BackendReach.Build([source], invocations,
            [new InboundEntryPoint("ep", Web, "webforms_page", "OrdersPage", null, "src/Web/Orders.aspx.cs", 1)])[Web].Single();

        Assert.Equal(BackendReach.Yes, reach.Status);
        var byId = reach.Calls.ToDictionary(c => c.InvocationId);
        Assert.Equal(["OrdersPage", "Page_Load", "BindGrid"], byId["db-load"].Via);
        Assert.True(byId["db-load"].Conditional);
        Assert.Equal(["OrdersPage", "Save_Click"], byId["db-save"].Via);
        // OnClientClick and a plain HTML onclick name script, not server code.
        Assert.False(byId.ContainsKey("db-delete"));
        Assert.All(reach.Flow, f => Assert.Equal(f.Depth + 1, f.Via.Count));
    }

    // ---------- 5. handlers and modules declared in another project ----------

    private const string HandlerConfig = """
        <configuration>
          <system.webServer>
            <handlers>
              <add name="Export" path="export.axd" verb="GET" type="Shop.Shared.ExportHandler, Shop.Shared" />
            </handlers>
          </system.webServer>
        </configuration>
        """;

    private const string SharedHandler = """
        namespace Shop.Shared
        {
            public abstract class HandlerBase : IHttpHandler
            {
                public void ProcessRequest(HttpContext context)
                {
                    Export(context);
                }
                protected abstract void Export(HttpContext context);
            }
            public class ExportHandler : HandlerBase
            {
                protected override void Export(HttpContext context)
                {
                    WriteRows();
                }
                private void WriteRows() { }
            }
        }
        """;

    [Fact]
    public void A_handler_registered_in_one_project_and_declared_in_another_is_located_there_with_its_run_method()
    {
        var web = ProjectSource.FromText(Web, new Dictionary<string, string>(), null, [("src/Web/Web.config", HandlerConfig)]);
        var shared = ProjectSource.FromText(Shared, new Dictionary<string, string> { ["src/Shared/Handlers.cs"] = SharedHandler });
        var repository = new RepositoryFiles([], [ConfigFile.Parse("src/Web/Web.config", HandlerConfig)]);
        ProjectEntryPoints Detect(IReadOnlyList<DeclaredType>? declarations) => EntryPointPipeline.Detect(
            Guid.Empty, new InputProject(Web, Guid.Empty, null, []), web, WcfContractIndex.Build([web, shared], repository), repository,
            new HashSet<string>(StringComparer.Ordinal) { "Shop.Shared.ExportHandler" }, declarations);

        var before = Detect(null).EntryPoints.Single(e => e.Handler.Type == "ExportHandler");
        var export = Detect(shared.Types).EntryPoints.Single(e => e.Handler.Type == "ExportHandler");
        Assert.Equal(("src/Shared/Handlers.cs", "ProcessRequest", true), (export.Handler.FilePath, export.Handler.Member, export.HttpHandler!.InRepository));
        Assert.Equal(before.EntryPointId, export.EntryPointId);   // the id survives the upgrade

        // The walker finds the type in the other project and walks ProcessRequest, inherited from its base.
        var invocation = Database("db", "Exports", At("src/Shared/Handlers.cs", LineOf(SharedHandler, "WriteRows();")));
        var reach = BackendReach.Build([web, shared], [invocation],
            [new InboundEntryPoint(export.EntryPointId, Web, export.Kind, "ExportHandler", export.Handler.Member, export.Handler.FilePath, export.Handler.LineStart)])[Web].Single();
        Assert.Equal(BackendReach.Yes, reach.Status);
        Assert.Equal(["ProcessRequest", "ExportHandler.Export"], Assert.Single(reach.Calls).Via);

        // An older entry-point-inventory, which named no member, is walked from ProcessRequest too.
        var older = BackendReach.Build([web, shared], [invocation],
            [new InboundEntryPoint("old", Web, "http_handler", "ExportHandler", null, "src/Web/Web.config", 5)])[Web].Single();
        Assert.Equal(BackendReach.Yes, older.Status);
    }

    // ---------- 6. event subscriptions ----------

    private const string Subscriptions = """
        public class Worker
        {
            private readonly Timer _timer;
            private readonly Button _button;
            public void Start()
            {
                _button.Click += Save_Click;
                _timer.Elapsed += new ElapsedEventHandler(Tick);
            }
            private void Save_Click(object sender, EventArgs e)
            {
                Save();
            }
            private void Tick(object sender, ElapsedEventArgs e)
            {
                Poll();
            }
            private void Save() { }
            private void Poll() { }
        }
        """;

    [Fact]
    public void An_event_subscription_is_followed_as_a_call()
    {
        var source = Project(Web, new Dictionary<string, string> { ["src/Web/Worker.cs"] = Subscriptions });
        var invocations = new[]
        {
            Database("db-save", "Orders", At("src/Web/Worker.cs", LineOf(Subscriptions, "        Save();"))),
            Database("db-poll", "Orders", At("src/Web/Worker.cs", LineOf(Subscriptions, "Poll();"))),
        };
        var reach = BackendReach.Build([source], invocations,
            [new InboundEntryPoint("ep", Web, "hosted_service", "Worker", "Start", "src/Web/Worker.cs", 5)])[Web].Single();

        var byId = reach.Calls.ToDictionary(c => c.InvocationId);
        Assert.Equal(["Start", "Save_Click"], byId["db-save"].Via);
        Assert.Equal(["Start", "Tick"], byId["db-poll"].Via);
    }

    // ---------- 7. minimal API lambdas in top-level statements ----------

    private const string Program = """
        var app = WebApplication.CreateBuilder(args).Build();
        app.MapGet("/orders", (OrderService orders) => orders.List());
        app.MapGet("/health", () => "ok");
        app.MapPost("/orders", (ShopDb db, Order order) => { db.Orders.Add(order); return db.SaveChanges(); });
        app.Run();
        """;

    private const string Services = """
        public class OrderService
        {
            public object List()
            {
                return Fetch();
            }
            private object Fetch() => null;
        }
        public class ShopDb : DbContext
        {
            public DbSet<Order> Orders { get; set; }
        }
        public static class Registration
        {
            public static void Add(IServiceCollection services) => services.AddDbContext<ShopDb>(o => o.UseSqlServer("Shop"));
        }
        """;

    [Fact]
    public void A_minimal_api_lambda_in_top_level_statements_is_walked_as_the_handler()
    {
        var source = Project(Web, new Dictionary<string, string> { ["src/Web/Program.cs"] = Program, ["src/Web/Services.cs"] = Services });
        var invocations = new[]
        {
            Database("db-orders", "Orders", At("src/Web/Services.cs", LineOf(Services, "return Fetch();"))),
            Database("db-shop", "Shop"),
        };
        InboundEntryPoint Entry(string id, string marker) =>
            new(id, Web, "http_minimal_api", "Program", "<top-level statements>", "src/Web/Program.cs", LineOf(Program, marker));
        var reach = BackendReach.Build([source], invocations,
            [Entry("ep-list", "MapGet(\"/orders\""), Entry("ep-health", "/health"), Entry("ep-add", "MapPost")])[Web].ToDictionary(r => r.EntryPointId);

        var list = Assert.Single(reach["ep-list"].Calls);
        Assert.Equal("db-orders", list.InvocationId);
        Assert.Equal(["<top-level statements>", "OrderService.List"], list.Via);
        Assert.Equal(BackendReach.No, reach["ep-health"].Status);
        var add = Assert.Single(reach["ep-add"].Calls);
        Assert.Equal(("db-shop", "Shop: Orders, SaveChanges", 0), (add.InvocationId, add.Operation, add.Depth));
    }

    // ---------- the real pipeline ----------

    [Fact]
    public void The_pipeline_loads_page_markup_and_its_artifact_conforms()
    {
        var project = new OutboundInputProject(Web, Guid.NewGuid(), null, [], []);
        var source = Project(Web, new Dictionary<string, string>
        {
            ["src/Web/Orders.aspx.cs"] = PageCode.Replace("private void SaveOrder() { }",
                "private void SaveOrder() { using (var c = new SqlConnection(ConfigurationManager.ConnectionStrings[\"Orders\"].ConnectionString)) { } }"),
        }, [("src/Web/Orders.aspx", PageMarkup)]);
        var config = RepositoryConfig.FromText([("src/Web/Web.config", """
            <configuration>
              <connectionStrings>
                <add name="Orders" connectionString="Data Source=db01.example.com;Initial Catalog=Orders;Integrated Security=True" providerName="System.Data.SqlClient" />
              </connectionStrings>
            </configuration>
            """)]);
        var results = Conformance.Checked(OutboundPipeline.Detect(Guid.Empty, [(project, source)], config,
            [new InboundEntryPoint("ep", Web, "webforms_page", "OrdersPage", null, "src/Web/Orders.aspx.cs", 1)], TestMatrices.Soap));

        var reach = Assert.Single(Assert.Single(results).EntryPointBackend);
        Assert.Equal(BackendReach.Yes, reach.Status);
        Assert.Contains(reach.Calls, c => c.Via.SequenceEqual(new[] { "OrdersPage", "Save_Click", "SaveOrder" }));
        Assert.True(new MarkupFiles().IsCandidate("src/Web/Orders.aspx"));
    }
}
