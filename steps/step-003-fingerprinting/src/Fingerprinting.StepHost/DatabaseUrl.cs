using System.Text.RegularExpressions;
using Npgsql;

namespace Fingerprinting.StepHost;

public static partial class DatabaseUrl
{
    [GeneratedRegex(@"^(postgres(?:ql)?)\+[a-zA-Z0-9_]+://")]
    private static partial Regex DriverSuffix();

    [GeneratedRegex(@"(?:^|\s)-c\s*search_path=([A-Za-z0-9_]+)")]
    private static partial Regex SearchPathOption();

    /// <summary>How long a step waits to connect to the database.</summary>
    public const int ConnectSeconds = 60;

    /// <summary>
    /// Converts a libpq-style URL — optionally carrying a SQLAlchemy "+driver"
    /// suffix, e.g. <c>postgresql+psycopg://host:port/db?options=-csearch_path%3Dschema</c>
    /// — into an Npgsql keyword/value connection string. Npgsql, unlike psycopg,
    /// does not parse URI-style connection strings directly.
    ///
    /// The platform's URLs carry no credentials (01-ENVIRONMENT-SETUP.md section
    /// 10): the username and password come from the environment, PGUSER and
    /// PGPASSWORD, which the platform sets in the process this step inherits.
    /// The schema comes from the <c>options</c> query parameter's search_path.
    /// A URL that does carry user information is still read.
    /// </summary>
    public static string ToNpgsqlConnectionString(string databaseUrl)
    {
        var withoutDriver = DriverSuffix().Replace(databaseUrl, "$1://");
        var uri = new Uri(withoutDriver);

        var builder = new NpgsqlConnectionStringBuilder
        {
            Host = uri.Host,
            Port = uri.IsDefaultPort ? 5432 : uri.Port,
            Database = Uri.UnescapeDataString(uri.AbsolutePath.TrimStart('/')),
            // The step waits for the database as the platform's Python side does: Npgsql's own limits (15 s to
            // connect, 30 s a command) failed whole discoveries on a busy machine while nothing was wrong
            // (2026-12-18). A connection gets a minute; a command has no limit of its own, since the step's time
            // and stall limits (app.workflow.time_limits) end a step that truly hangs.
            Timeout = ConnectSeconds,
            CommandTimeout = 0,
        };

        // Named like the process that started it (PGAPPNAME), so its sessions are found with that process's own:
        // the test run's lock-wait report and teardown look for sessions by this name.
        var applicationName = Environment.GetEnvironmentVariable("PGAPPNAME");
        if (!string.IsNullOrEmpty(applicationName))
        {
            builder.ApplicationName = applicationName;
        }

        var userInfo = uri.UserInfo;
        if (!string.IsNullOrEmpty(userInfo))
        {
            var parts = userInfo.Split(':', 2);
            builder.Username = Uri.UnescapeDataString(parts[0]);
            if (parts.Length > 1)
            {
                builder.Password = Uri.UnescapeDataString(parts[1]);
            }
        }
        else
        {
            builder.Username = Environment.GetEnvironmentVariable("PGUSER");
            builder.Password = Environment.GetEnvironmentVariable("PGPASSWORD");
        }

        foreach (var pair in uri.Query.TrimStart('?').Split('&', StringSplitOptions.RemoveEmptyEntries))
        {
            var kv = pair.Split('=', 2);
            if (kv.Length == 2 && kv[0] == "options")
            {
                var match = SearchPathOption().Match(Uri.UnescapeDataString(kv[1]));
                if (match.Success)
                {
                    builder.SearchPath = match.Groups[1].Value;
                }
            }
        }

        return builder.ConnectionString;
    }
}
