using Fingerprinting.StepHost;
using Npgsql;
using Xunit;

namespace Fingerprinting.Dependencies.Tests;

/// <summary>01-ENVIRONMENT-SETUP.md section 10: the platform's URLs carry no credentials, and name the schema as the
/// connection's search_path. The step programs take the username and password from PGUSER and PGPASSWORD.</summary>
public sealed class DatabaseUrlTests
{
    [Fact]
    public void A_credential_free_url_takes_its_login_from_the_environment_and_its_schema_from_the_options()
    {
        var user = Environment.GetEnvironmentVariable("PGUSER");
        var password = Environment.GetEnvironmentVariable("PGPASSWORD");
        try
        {
            Environment.SetEnvironmentVariable("PGUSER", "platform_user");
            Environment.SetEnvironmentVariable("PGPASSWORD", "s3cret");
            var built = new NpgsqlConnectionStringBuilder(DatabaseUrl.ToNpgsqlConnectionString(
                "postgresql+psycopg://db.corp.example:5433/modernization?options=-csearch_path%3Dmodplatform"));
            Assert.Equal(("db.corp.example", 5433, "modernization"), (built.Host, built.Port, built.Database));
            Assert.Equal(("platform_user", "s3cret"), (built.Username, built.Password));
            Assert.Equal("modplatform", built.SearchPath);
        }
        finally
        {
            Environment.SetEnvironmentVariable("PGUSER", user);
            Environment.SetEnvironmentVariable("PGPASSWORD", password);
        }
    }

    [Fact]
    public void A_step_waits_for_a_busy_database_and_its_sessions_carry_the_starting_process_s_name()
    {
        var name = Environment.GetEnvironmentVariable("PGAPPNAME");
        try
        {
            Environment.SetEnvironmentVariable("PGAPPNAME", "test_run_20261218000000_abcdef");
            var built = new NpgsqlConnectionStringBuilder(DatabaseUrl.ToNpgsqlConnectionString("postgresql://u:p@localhost/db"));
            Assert.Equal(60, built.Timeout);
            Assert.Equal(0, built.CommandTimeout);
            Assert.Equal("test_run_20261218000000_abcdef", built.ApplicationName);

            Environment.SetEnvironmentVariable("PGAPPNAME", null);
            Assert.Null(new NpgsqlConnectionStringBuilder(DatabaseUrl.ToNpgsqlConnectionString("postgresql://u:p@localhost/db")).ApplicationName);
        }
        finally
        {
            Environment.SetEnvironmentVariable("PGAPPNAME", name);
        }
    }

    [Fact]
    public void A_url_without_options_has_no_search_path()
    {
        var built = new NpgsqlConnectionStringBuilder(DatabaseUrl.ToNpgsqlConnectionString("postgresql://u:p@localhost/db"));
        Assert.Equal(("u", "p", 5432), (built.Username, built.Password, built.Port));
        Assert.Null(built.SearchPath);
    }
}
