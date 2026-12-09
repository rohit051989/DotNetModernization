using System.Text.Json;
using Fingerprinting.Cli;
using Fingerprinting.Domain;
using Fingerprinting.Extractors;
using Fingerprinting.StepHost;
using Xunit;

namespace Fingerprinting.Tests;

/// <summary>
/// Registry 1.18.0: CredentialExtractor — secrets and X509 certificates kept where anyone reading the repository
/// can see them. Each unsafe case is found, each safe case (vault reference, placeholder, empty value, environment
/// variable, public certificate, thumbprint, store) is not, and no secret value ever reaches a signal (Part G).
/// </summary>
public sealed class CredentialExtractorTests
{
    private const string SecretPassword = "Sup3r-S3cret-Pa55";
    private const string SecretApiKey = "ak_live_9f8e7d6c5b4a";
    private const string SecretClient = "cs~Zx9Yw8Vu7Ts6";
    private const string Thumbprint = "A1B2C3D4E5F60718293A4B5C6D7E8F9012345678";
    private const string Pem = "-----BEGIN CERTIFICATE-----\nMIIBszCCAVmgAwIBAgIUQ0FBQkJD\n-----END CERTIFICATE-----";
    private static readonly string Der = "MII" + new string('A', 200);

    [Fact]
    public async Task StandalonePipeline_WritesCredentialSignalsValidAgainstDeclaredSchema()
    {
        using var repo = new TempRepo();
        repo.Write("Test.csproj", "<Project Sdk=\"Microsoft.NET.Sdk\" />");
        repo.Write("Secrets.cs", $$"""class Secrets { const string Password = "{{SecretPassword}}"; }""");
        var inventory = new SolutionProjectInventory
        {
            RepositoryId = Guid.NewGuid(),
            RepositorySlug = "credential-fixture",
            Projects = [new InventoryProject { RelativePath = "Test.csproj", ParseStatus = "success", StructuralType = "csharp_project" }],
        };
        repo.Write("inventory.json", JsonSerializer.Serialize(inventory, EnvelopeJson.Options));
        var output = Path.Combine(repo.Root, "output");
        using var error = new StringWriter();

        var exit = await EntryPoint.RunAsync(
            ["--repo", repo.Root, "--inventory", Path.Combine(repo.Root, "inventory.json"), "--out", output],
            TextReader.Null, TextWriter.Null, error);

        Assert.True(exit == 0, error.ToString());
        var json = await File.ReadAllTextAsync(Path.Combine(output, "application-fingerprint.json"));
        using var artifact = JsonDocument.Parse(json);
        var version = artifact.RootElement.GetProperty("artifactVersion").GetString();
        var registrationPath = Path.GetFullPath(Path.Combine(AppContext.BaseDirectory, "..", "..", "..", "..", "..",
            "registration", "application-fingerprinting.json"));
        using var registration = JsonDocument.Parse(await File.ReadAllTextAsync(registrationPath));
        var declared = registration.RootElement.GetProperty("produces").EnumerateArray()
            .Single(p => p.GetProperty("artifact_type").GetString() == "application-fingerprint");
        Assert.Equal(declared.GetProperty("artifact_version").GetString(), version);
        Assert.Contains(CredentialExtractor.HardcodedSecret, json);
        Assert.DoesNotContain(SecretPassword, json);
    }

    // ---- code: certificates ----

    [Fact]
    public async Task Code_CertificatePathsAndPasswords_NotThumbprintsPublicCertificatesOrResources()
    {
        using var repo = new TempRepo();
        repo.Write("Certificates.cs", $$"""
            using System;
            using System.IO;
            using System.Security.Cryptography.X509Certificates;
            class Certificates
            {
                X509Certificate2 FromFile() => new X509Certificate2(@"C:\certs\api.pfx", "{{SecretPassword}}");
                X509Certificate2 FromSettings(string certificateBase64, string key) => new X509Certificate2(Convert.FromBase64String(certificateBase64), key);
                X509Certificate2 FromPem() => X509Certificate2.CreateFromPemFile("/etc/tls/client.pem", "/etc/tls/client.key");
                X509Certificate2 FromLoader(string path) => X509CertificateLoader.LoadPkcs12FromFile(path, "{{SecretPassword}}");
                X509Certificate2 PublicRoot() => new X509Certificate2("certs/root-ca.cer");
                string PublicKey() => Path.Combine(folder, "public.key");
                X509Certificate2 FromStore(X509Store store) => store.Certificates.Find(X509FindType.FindByThumbprint, "{{Thumbprint}}", false)[0];
                private const string SigningThumbprint = "{{Thumbprint}}";
                Stream Embedded() => typeof(Certificates).Assembly.GetManifestResourceStream("App.Certs.client.pfx");
            }
            """);

        var signals = await Extract(repo);

        Assert.Equal(["certificate password", "certificate path: /etc/tls/client.key", "certificate path: /etc/tls/client.pem",
                      @"certificate path: C:\certs\api.pfx"], Values(signals, CredentialExtractor.HardcodedCertificate));
        Assert.Equal(2, signals.Single(s => s.Value == "certificate password").OccurrenceCount);
        Assert.Equal(6, signals.Single(s => s.Value == @"certificate path: C:\certs\api.pfx").Evidence[0].LineStart);
        // The certificate's password is a certificate finding only.
        Assert.DoesNotContain(signals, s => s.Name == CredentialExtractor.HardcodedSecret);
        AssertNoSecretValue(signals);
    }

    [Fact]
    public async Task Code_CertificateContent_PemDerAndBase64()
    {
        using var repo = new TempRepo();
        repo.Write("Embedded.cs", $$"""
            using System;
            using System.Security.Cryptography.X509Certificates;
            class Embedded
            {
                private const string CertificatePem = "{{Pem.Replace("\n", "\\n")}}";
                private const string CertificateDer = "{{Der}}";
                private const string CertificatePassword = "{{SecretPassword}}";
                private const string CertificateKey = "vault:partner-cert-key";
                X509Certificate2 Load() => new X509Certificate2(Convert.FromBase64String("MIIBszCCAVmgAwIBAgIU"), "");
            }
            """);

        var signals = await Extract(repo);

        Assert.Equal(["certificate password", "certificate text"], Values(signals, CredentialExtractor.HardcodedCertificate));
        Assert.Equal(3, signals.Single(s => s.Value == "certificate text").OccurrenceCount);
        Assert.Equal(1, signals.Single(s => s.Value == "certificate password").OccurrenceCount);
        AssertNoSecretValue(signals);
        Assert.DoesNotContain(signals, s => (s.Value ?? "").Contains("MII", StringComparison.Ordinal));
    }

    [Fact]
    public async Task Code_MessagingClientCertificatePaths()
    {
        using var repo = new TempRepo();
        repo.Write("Messaging.cs", """
            static class Messaging
            {
                static ConnectionFactory Rabbit() => new() { Ssl = new SslOption { Enabled = true, CertPath = "/etc/rabbit/client.p12" } };
                static ProducerConfig Kafka() => new() { SslCertificateLocation = "/etc/kafka/client.pem", SslCaLocation = "/etc/kafka/ca.crt" };
            }
            """);

        var signals = await Extract(repo);

        Assert.Equal(["certificate path: /etc/kafka/client.pem", "certificate path: /etc/rabbit/client.p12"],
            Values(signals, CredentialExtractor.HardcodedCertificate));
    }

    // ---- code: secrets ----

    [Fact]
    public async Task Code_HardcodedSecrets_ByKind_NeverByValue()
    {
        using var repo = new TempRepo();
        repo.Write("Secrets.cs", $$"""
            using System.Net;
            using System.Net.Http.Headers;
            class Secrets
            {
                private const string DbPassword = "{{SecretPassword}}";
                private const string ApiKey = "{{SecretApiKey}}";
                private const string JwtSigningKey = "{{SecretClient}}-signing";
                private const string Connection = "Server=db01;Database=Orders;User Id=app;Password={{SecretPassword}};";
                void Run(HttpClient client, ConfidentialClientApplicationBuilder msal)
                {
                    client.DefaultRequestHeaders.Add("x-api-key", "{{SecretApiKey}}");
                    client.DefaultRequestHeaders.Authorization = new AuthenticationHeaderValue("Bearer", "eyJhbGciOiJIUzI1NiJ9.abc");
                    var credential = new NetworkCredential("svc", "{{SecretPassword}}");
                    var secret = new ClientSecretCredential("tenant", "client", "{{SecretClient}}");
                    msal.WithClientSecret("{{SecretClient}}");
                    var settings = new Settings { Password = "{{SecretPassword}}" };
                }
            }
            """);
        // Safe: references, placeholders, environment variables, names and text.
        repo.Write("NotSecrets.cs", """
            using System;
            class NotSecrets
            {
                private const string PasswordKey = "Database:Password";
                private const string ApiKeyHeaderName = "X-Api-Key";
                private const string TokenVariable = "ACCESS_TOKEN";
                private const string ClientSecret = "vault:orders-client-secret";
                private const string RedisPassword = "${REDIS_PASSWORD}";
                private const string PasswordErrorMessage = "The password you entered is wrong.";
                private const string Password = "password";
                private const string CacheKey = "orders:all";
                private const string Connection = "Server=db01;Database=Orders;Integrated Security=true;";
                void Run(Settings settings) { settings.Password = Environment.GetEnvironmentVariable("DB_PASSWORD"); }
            }
            """);

        var signals = await Extract(repo);
        var hardcoded = signals.Where(s => s.Name == CredentialExtractor.HardcodedSecret).ToList();

        Assert.Equal(["api key", "client secret", "connection string password", "password", "signing key", "token"],
            Values(signals, CredentialExtractor.HardcodedSecret));
        Assert.All(hardcoded, s => Assert.Equal("Secrets.cs", s.SourcePath));
        // DbPassword, the NetworkCredential password and Settings.Password.
        Assert.Equal(3, hardcoded.Single(s => s.Value == "password").OccurrenceCount);
        Assert.Contains(hardcoded.Single(s => s.Value == "password").Evidence, e => e.Member == "DbPassword");
        Assert.DoesNotContain(signals, s => s.SourcePath == "NotSecrets.cs");
        AssertNoSecretValue(signals);
    }

    // ---- configuration ----

    [Fact]
    public async Task AppSettings_WrittenSecretsAndCertificates_NotVaultEmptyOrPlaceholders()
    {
        using var repo = new TempRepo();
        repo.Write("appsettings.json", $$"""
            {
              "ConnectionStrings": {
                "Orders": "Server=db;Database=Orders;User Id=app;Password={{SecretPassword}};",
                "Reports": "Server=db;Database=Reports;Integrated Security=true;",
                "Vaulted": "vault:orders-db"
              },
              "Smtp": { "Host": "smtp.example.com", "Password": "{{SecretPassword}}" },
              "Jwt": { "SigningKey": "{{SecretClient}}" },
              "Api": { "ApiKey": "", "Token": "${API_TOKEN}" },
              "Payments": { "ClientSecret": "vault:payments-secret" },
              "Certificates": {
                "CreditCheck": { "CertificateBase64": "vault:cc-cert", "CertificateKey": "vault:cc-cert-key", "CertificateName": "CreditCheck" },
                "Partner": { "Path": "certs/partner.pfx", "Password": "{{SecretPassword}}" },
                "Inline": { "CertificateBase64": "{{Der}}" },
                "Signing": { "Thumbprint": "{{Thumbprint}}", "StoreName": "My" },
                "Root": { "Path": "certs/root-ca.crt" }
              },
              "Kestrel": {
                "Certificates": { "Default": { "Path": "/etc/tls/server.pfx", "Password": "" } },
                "EndpointDefaults": { "ClientCertificateMode": "RequireCertificate" }
              }
            }
            """);

        var signals = await Extract(repo);

        Assert.Equal(["ConnectionStrings:Orders (connection string password)", "Jwt:SigningKey", "Smtp:Password"],
            Values(signals, CredentialExtractor.SecretInConfig));
        Assert.Equal(
        [
            "certificate password: Certificates:Partner:Password",
            "certificate path: /etc/tls/server.pfx (Kestrel:Certificates:Default:Path)",
            "certificate path: certs/partner.pfx (Certificates:Partner:Path)",
            "certificate text: Certificates:Inline:CertificateBase64",
        ], Values(signals, CredentialExtractor.CertInConfig));
        Assert.All(signals, s => Assert.Equal(SignalTypes.ConfigElement, s.Type));
        Assert.All(signals, s => Assert.NotNull(s.Evidence.Single().LineStart));
        AssertNoSecretValue(signals);
        Assert.DoesNotContain(signals, s => (s.Value ?? "").Contains("MII", StringComparison.Ordinal));
    }

    [Fact]
    public async Task WebConfig_WrittenSecretsAndCertificates_NotVaultEmptyAutoGenerateOrStore()
    {
        using var repo = new TempRepo();
        repo.Write("web.config", $$"""
            <?xml version="1.0"?>
            <configuration>
              <connectionStrings>
                <add name="Orders" connectionString="Server=db;Database=Orders;User Id=app;Password={{SecretPassword}};" />
                <add name="Reports" connectionString="Server=db;Database=Reports;Integrated Security=true;" />
              </connectionStrings>
              <appSettings>
                <add key="ApiKey" value="{{SecretApiKey}}" />
                <add key="ClientSecret" value="vault:orders-client-secret" />
                <add key="SmtpPassword" value="" />
                <add key="CertificatePassword" value="{{SecretPassword}}" />
                <add key="CertificatePath" value="C:\certs\payments.pfx" />
                <add key="SigningCertThumbprint" value="{{Thumbprint}}" />
              </appSettings>
              <system.net>
                <mailSettings><smtp from="noreply@example.com"><network host="smtp" userName="svc" password="{{SecretPassword}}" /></smtp></mailSettings>
              </system.net>
              <system.web>
                <machineKey validationKey="0A1B2C3D4E5F" decryptionKey="AutoGenerate,IsolateApps" />
              </system.web>
              <system.serviceModel>
                <behaviors><serviceBehaviors><behavior><serviceCredentials>
                  <serviceCertificate findValue="CN=orders" storeLocation="LocalMachine" storeName="My" x509FindType="FindBySubjectName" />
                </serviceCredentials></behavior></serviceBehaviors></behaviors>
              </system.serviceModel>
            </configuration>
            """);
        // A generated machineKey holds no secret.
        repo.Write("Other/web.config", """
            <configuration><system.web><machineKey validationKey="AutoGenerate,IsolateApps" decryptionKey="AutoGenerate,IsolateApps" /></system.web></configuration>
            """);

        var signals = await Extract(repo);

        Assert.Equal(["appSettings: ApiKey", "connectionStrings: Orders (connection string password)", "machineKey", "network password"],
            Values(signals, CredentialExtractor.SecretInConfig));
        Assert.Equal(["certificate password: appSettings: CertificatePassword", @"certificate path: C:\certs\payments.pfx (appSettings: CertificatePath)"],
            Values(signals, CredentialExtractor.CertInConfig));
        Assert.All(signals, s => Assert.Equal("web.config", s.SourcePath));
        AssertNoSecretValue(signals);
        Assert.DoesNotContain(signals, s => (s.Value ?? "").Contains("0A1B2C3D4E5F", StringComparison.Ordinal));
    }

    [Fact]
    public async Task SetParameters_WrittenSecretsOnly()
    {
        using var repo = new TempRepo();
        var deploy = new Fingerprinting.Analysis.DeployParameterFile("Deploy/SetParam.PROD.xml", "PROD", null,
        [
            new Fingerprinting.Analysis.DeployParameter("Db-Password", SecretPassword, 3),
            new Fingerprinting.Analysis.DeployParameter("Orders Connection", $"Server=db;User Id=app;Password={SecretPassword};", 4),
            new Fingerprinting.Analysis.DeployParameter("ApiKey", "", 5),
            new Fingerprinting.Analysis.DeployParameter("CertificatePassword", SecretPassword, 6),
            new Fingerprinting.Analysis.DeployParameter("Service Url", "https://orders.example.com", 7),
        ]);

        var signals = await Extract(repo, [deploy]);

        Assert.Equal(["Db-Password", "Orders Connection"], Values(signals, CredentialExtractor.SecretInConfig));
        Assert.Equal(["certificate password: CertificatePassword"], Values(signals, CredentialExtractor.CertInConfig));
        Assert.All(signals, s => Assert.Equal("Deploy/SetParam.PROD.xml", s.SourcePath));
        AssertNoSecretValue(signals);
    }

    // ---- files ----

    [Fact]
    public async Task Files_PrivateKeysAndSecretFiles_NotPublicCertificates()
    {
        using var repo = new TempRepo();
        repo.Write("certs/server.pfx", "binary");
        repo.Write("certs/ca.crt", "public");
        repo.Write("certs/client.pem", "-----BEGIN PRIVATE KEY-----\nMIIE\n-----END PRIVATE KEY-----\n");
        repo.Write("certs/chain.pem", "-----BEGIN CERTIFICATE-----\nMIIB\n-----END CERTIFICATE-----\n");
        repo.Write("certs/notes.pem", "-----BEGIN CERTIFICATE-----\nNO PRIVATE KEY HERE\n-----END CERTIFICATE-----\n");
        repo.Write("keys/signing.key", "-----BEGIN RSA PRIVATE KEY-----\nMIIE\n-----END RSA PRIVATE KEY-----\n");
        repo.Write("keys/verify.key", "-----BEGIN PUBLIC KEY-----\nMIIB\n-----END PUBLIC KEY-----\n");
        repo.Write("keys/public.pem", "-----BEGIN PRIVATE KEY-----\nnamed public\n-----END PRIVATE KEY-----\n");
        repo.Write("keys/id_rsa", "key");
        repo.Write("signing.snk", "not X509");
        repo.Write(".env", $"DB_PASSWORD={SecretPassword}\nAPI_KEY=\nLOG_LEVEL=Debug\n# SECRET_TOKEN=old\nREDIS_PASSWORD=${{REDIS_PASSWORD}}\nCERT_PASSWORD={SecretPassword}\n");
        repo.Write(".env.example", "DB_PASSWORD=changeme\n");
        repo.Write("docker-compose.yml", $"""
            services:
              api:
                environment:
                  - DB_PASSWORD={SecretPassword}
                  - ASPNETCORE_ENVIRONMENT=Production
                  - Kestrel__Certificates__Default__Password={SecretPassword}
                  CLIENT_SECRET: "{SecretClient}"
                  API_TOKEN: ${"{API_TOKEN}"}
            """);
        repo.Write("Properties/PublishProfiles/Prod.pubxml", $"""
            <Project><PropertyGroup><UserName>deploy</UserName><Password>{SecretPassword}</Password></PropertyGroup></Project>
            """);
        repo.Write("nuget.config", $"""
            <configuration><packageSourceCredentials><Internal>
              <add key="Username" value="build" />
              <add key="ClearTextPassword" value="{SecretPassword}" />
            </Internal></packageSourceCredentials></configuration>
            """);

        var signals = await Extract(repo);

        Assert.Equal([".key", ".pem", ".pfx", "private key"], Values(signals, CredentialExtractor.CertificateFile));
        Assert.Equal(["certs/client.pem"], signals.Where(s => s.Value == ".pem").Select(s => s.SourcePath).ToList());
        Assert.Equal(["keys/signing.key"], signals.Where(s => s.Value == ".key").Select(s => s.SourcePath).ToList());
        Assert.Equal(
        [
            "docker-compose: CLIENT_SECRET",
            "docker-compose: DB_PASSWORD",
            "env file: DB_PASSWORD",
            "nuget.config: Internal/ClearTextPassword",
            "publish profile: Password",
        ], Values(signals, CredentialExtractor.SecretFileEntry));
        Assert.Equal(["certificate password: docker-compose: Kestrel__Certificates__Default__Password", "certificate password: env file: CERT_PASSWORD"],
            Values(signals, CredentialExtractor.CertInConfig));
        Assert.Equal(1, signals.Single(s => s.Value == "env file: DB_PASSWORD").Evidence[0].LineStart);
        AssertNoSecretValue(signals);
    }

    [Fact]
    public void RepositoryLevel_FilesOutsideEveryProject()
    {
        using var repo = new TempRepo();
        repo.Write("src/Api/Api.csproj", "<Project />");
        repo.Write("src/Api/api.pfx", "binary");
        repo.Write("deploy/certs/root.pfx", "binary");
        repo.Write("deploy/certs/root.crt", "public");
        repo.Write(".env", $"DB_PASSWORD={SecretPassword}\n");

        var signals = FileIndicatorExtractor.ExtractRepositoryLevel(
            repo.Root, [Path.Combine(repo.Root, "src", "Api")], CancellationToken.None);

        Assert.Equal(["deploy/certs/root.pfx"],
            signals.Where(s => s.Name == CredentialExtractor.CertificateFile).Select(s => s.SourcePath).ToList());
        Assert.Equal(["env file: DB_PASSWORD"], Values(signals, CredentialExtractor.SecretFileEntry));
        AssertNoSecretValue(signals);
    }

    // ---- helpers ----

    private static void AssertNoSecretValue(IEnumerable<Signal> signals)
    {
        foreach (var signal in signals)
        {
            var text = $"{signal.Value}|{string.Join("|", signal.Evidence.Select(e => $"{e.Member}|{e.DeclaringType}|{e.MatchedValue}|{e.SnippetHash}"))}";
            Assert.DoesNotContain(SecretPassword, text);
            Assert.DoesNotContain(SecretApiKey, text);
            Assert.DoesNotContain(SecretClient, text);
            Assert.DoesNotContain("BEGIN CERTIFICATE", text);
        }
    }

    private static async Task<IReadOnlyList<Signal>> Extract(
        TempRepo repo, IReadOnlyList<Fingerprinting.Analysis.DeployParameterFile>? deployFiles = null)
    {
        var result = await new CredentialExtractor().ExtractAsync(new ProjectContext
        {
            ProjectId = Guid.NewGuid(),
            RepositoryRoot = repo.Root,
            ProjectRelativePath = "Test.csproj",
            ProjectDirectory = repo.Root,
            DeployParameterFiles = deployFiles ?? [],
        }, CancellationToken.None);
        Assert.All(result.Signals, s => Assert.Equal(CredentialExtractor.ExtractorName, s.Extractor));
        return result.Signals;
    }

    private static List<string> Values(IEnumerable<Signal> signals, string name) =>
        signals.Where(s => s.Name == name).Select(s => s.Value!).Distinct().OrderBy(v => v, StringComparer.Ordinal).ToList();

    private sealed class TempRepo : IDisposable
    {
        public string Root { get; } = Directory.CreateTempSubdirectory("fingerprinting-credentials-").FullName;

        public void Write(string relativePath, string content)
        {
            var path = Path.Combine(Root, relativePath.Replace('/', Path.DirectorySeparatorChar));
            Directory.CreateDirectory(Path.GetDirectoryName(path)!);
            File.WriteAllText(path, content);
        }

        public void Dispose()
        {
            try
            {
                Directory.Delete(Root, recursive: true);
            }
            catch (IOException)
            {
                // Best-effort cleanup.
            }
        }
    }
}
