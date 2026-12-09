using System.Text.Json;
using System.Text.RegularExpressions;
using System.Xml;
using System.Xml.Linq;
using Fingerprinting.Domain;
using Microsoft.CodeAnalysis;
using Microsoft.CodeAnalysis.CSharp;
using Microsoft.CodeAnalysis.CSharp.Syntax;

namespace Fingerprinting.Extractors;

/// <summary>
/// Registry 1.18.0: secrets and X509 certificates kept where anyone reading the repository can see them — not in
/// a safe place. Code (syntax only), appsettings*.json / web.config / app.config / Web Deploy SetParameters, and
/// files (private-key certificate files, .env, docker-compose, publish profiles, nuget.config).
///
/// Safe places are never reported: a <c>vault:</c> reference, a value read from an environment variable, a
/// <c>${VAR}</c> placeholder, an empty value, a public certificate (.cer / .crt / .der), a thumbprint or the
/// Windows certificate store.
///
/// Part G applies throughout: <b>a secret's value is never kept</b>. A value is read only to answer yes or no
/// (is one written? does a connection string carry a password? does a .pem hold a private key?). A finding is
/// recorded by its kind or its key's name and located by its line. A certificate's file path is not a secret and
/// is kept: it is where the code must change to load the certificate from the vault.
/// </summary>
public sealed class CredentialExtractor : IFingerprintExtractor
{
    public const string ExtractorName = "CredentialExtractor";

    /// <summary>A secret written in C# code: the kind (password, api key, token ...).</summary>
    public const string HardcodedSecret = "HARDCODED_SECRET";

    /// <summary>A certificate's content, password or fixed file path written in C# code.</summary>
    public const string HardcodedCertificate = "HARDCODED_CERTIFICATE";

    /// <summary>A secret written in a configuration file: the key's path.</summary>
    public const string SecretInConfig = "SECRET_IN_CONFIG";

    /// <summary>A certificate's content, password or file path written in a configuration file.</summary>
    public const string CertInConfig = "CERT_IN_CONFIG";

    /// <summary>A private-key certificate file kept in the repository.</summary>
    public const string CertificateFile = "CERTIFICATE_FILE";

    /// <summary>A secret written in .env, docker-compose, a publish profile or nuget.config.</summary>
    public const string SecretFileEntry = "SECRET_FILE_ENTRY";

    private const decimal HeuristicConfidence = 0.80m;
    private const int MaxValueLength = 200;

    /// <summary>Files that hold, or can hold, a private key. Public certificates (.cer, .crt, .der, .p7b) are not
    /// listed: they are public by design. A .pem counts only when it holds a private key.</summary>
    private static readonly string[] PrivateKeyExtensions = [".pfx", ".p12", ".key", ".jks", ".keystore", ".pem"];

    private static readonly HashSet<string> PrivateKeyFileNames = new(StringComparer.OrdinalIgnoreCase)
    {
        "id_rsa", "id_dsa", "id_ecdsa", "id_ed25519",
    };

    // A name whose last word says the value is text about a secret, not the secret.
    private static readonly HashSet<string> TextLastWords = new(StringComparer.OrdinalIgnoreCase)
    {
        "message", "error", "text", "label", "prompt", "description", "title", "hint", "regex", "pattern",
        "placeholder", "example", "sample", "field", "property", "column", "param", "parameter", "claim", "section",
        "prefix", "suffix", "id", "variable", "setting", "settings", "config",
        "configuration", "option", "options", "route", "template", "policy", "role", "roles", "scope", "scopes",
    };

    // Words that, before a final "Key", make a name key material: SigningKey, EncryptionKey, PrivateKey, JwtKey.
    private static readonly HashSet<string> KeyMaterialWords = new(StringComparer.OrdinalIgnoreCase)
    {
        "signing", "encryption", "encrypt", "decryption", "private", "hmac", "jwt", "secret", "master", "aes", "crypto",
    };

    private static readonly Regex CertSegment = new(@"certificate|^cert|cert$|cert[A-Z_]|x509|pfx",
        RegexOptions.IgnoreCase | RegexOptions.CultureInvariant);

    private static readonly Regex NameWords = new(@"[A-Z]?[a-z]+|[A-Z]+(?![a-z])|\d+", RegexOptions.CultureInvariant);
    private static readonly Regex Base64Der = new(@"^MII[A-Za-z0-9+/\r\n]{150,}={0,2}\s*$", RegexOptions.CultureInvariant);
    private static readonly Regex ConfigKeyPath = new(@"^[A-Za-z0-9_.\-]+(?::[A-Za-z0-9_.\-]+)+$", RegexOptions.CultureInvariant);
    private static readonly Regex EnvironmentName = new(@"^[A-Z][A-Z0-9]*(?:_[A-Z0-9]+)+$", RegexOptions.CultureInvariant);
    private static readonly Regex HeaderName = new(@"^[Xx]-[A-Za-z0-9-]+$", RegexOptions.CultureInvariant);
    private static readonly Regex DriveLetter = new(@"^[A-Za-z]:[\\/]", RegexOptions.CultureInvariant);
    private static readonly Regex IdentifierOnly = new(@"^[A-Za-z_]+$", RegexOptions.CultureInvariant);
    private static readonly Regex PemPrivateKey = new(@"-----BEGIN (?:[A-Z0-9]+ )*PRIVATE KEY-----", RegexOptions.CultureInvariant);

    public string Name => ExtractorName;

    public bool CanProcess(ProjectContext context) => Directory.Exists(context.ProjectDirectory);

    public async Task<ExtractorResult> ExtractAsync(ProjectContext context, CancellationToken cancellationToken)
    {
        var accumulator = new SignalAccumulator();

        var scan = SourceFileScanner.EnumerateCSharpFiles(context.RepositoryRoot, context.ProjectDirectory, cancellationToken);
        foreach (var file in scan.Files)
        {
            cancellationToken.ThrowIfCancellationRequested();
            SyntaxNode root;
            try
            {
                root = await SourceFileScanner.ParseAsync(file.AbsolutePath, cancellationToken);
            }
            catch (IOException)
            {
                continue;
            }

            new SourceWalk(root, file.RelativePath, accumulator).Run();
        }

        foreach (var filePath in FileSystemWalk.EnumerateProjectFiles(context.ProjectDirectory, cancellationToken))
        {
            var fileName = Path.GetFileName(filePath);
            var relativePath = FileSystemWalk.ToRepositoryRelativePath(context.RepositoryRoot, filePath);
            try
            {
                if (ConfigFileNames.IsAppSettings(fileName))
                {
                    FromAppSettings(JsonConfigWalker.Walk(filePath), relativePath, accumulator);
                }
                else if (ConfigFileNames.IsXmlConfig(fileName))
                {
                    FromXmlConfig(XDocument.Parse(File.ReadAllText(filePath), LoadOptions.SetLineInfo), relativePath, accumulator);
                }

                FromFile(filePath, relativePath, accumulator);
            }
            catch (Exception ex) when (ex is IOException or XmlException or JsonException or UnauthorizedAccessException)
            {
                // ConfigurationExtractor already reports an unparseable configuration file.
            }
        }

        // Web Deploy SetParameters files: a parameter named like a secret with a value written in it, or a
        // connection string carrying a password. Recorded by the parameter's name only.
        foreach (var file in context.DeployParameterFiles)
        {
            foreach (var parameter in file.Parameters)
            {
                var evidence = new Evidence { LineStart = parameter.Line, LineEnd = parameter.Line, SnippetHash = Hashing.Sha256Hex(parameter.Name) };
                var written = DeployParameterFiles.Classify(parameter) switch
                {
                    "sensitive" => Secrets.IsWrittenValue(parameter.RawValue),
                    "connection_string" => Secrets.CarriesPassword(parameter.RawValue),
                    _ => false,
                };
                if (written)
                {
                    AddConfig(accumulator, CertSegment.IsMatch(parameter.Name) ? CertInConfig : SecretInConfig,
                        CertSegment.IsMatch(parameter.Name) ? $"certificate password: {parameter.Name}" : parameter.Name,
                        file.RelativePath, evidence);
                }
            }
        }

        return new ExtractorResult { Signals = accumulator.Build(), Warnings = [] };
    }

    /// <summary>Private-key and secret files outside every project directory (a root <c>certs/</c> folder, a root
    /// <c>.env</c> or <c>docker-compose.yml</c>): repository-level signals, called from
    /// <see cref="FileIndicatorExtractor.ExtractRepositoryLevel"/>.</summary>
    public static IReadOnlyList<Signal> RepositoryLevelFileSignals(string filePath, string relativePath)
    {
        var accumulator = new SignalAccumulator();
        try
        {
            FromFile(filePath, relativePath, accumulator);
        }
        catch (Exception ex) when (ex is IOException or XmlException or UnauthorizedAccessException)
        {
            return [];
        }

        return accumulator.Build();
    }

    // ==== code ================================================================================================

    private sealed class SourceWalk(SyntaxNode root, string relativePath, SignalAccumulator accumulator)
    {
        private readonly HashSet<SyntaxNode> _handledLiterals = [];

        public void Run()
        {
            // Calls and creations first: they claim the literals they explain (a certificate path, an embedded
            // resource's name) before the literal pass looks at what is left.
            foreach (var node in root.DescendantNodes())
            {
                switch (node)
                {
                    case ObjectCreationExpressionSyntax creation:
                        OnCreation(creation, SyntaxHelpers.RightmostTypeName(creation.Type), creation.ArgumentList);
                        break;
                    case InvocationExpressionSyntax invocation:
                        OnInvocation(invocation);
                        break;
                    case AssignmentExpressionSyntax assignment:
                        OnAssignment(assignment);
                        break;
                    case VariableDeclaratorSyntax { Initializer: { } initializer } declarator:
                        OnNamedValue(declarator.Identifier.Text, initializer.Value, declarator);
                        break;
                    case PropertyDeclarationSyntax property when (property.Initializer?.Value ?? property.ExpressionBody?.Expression) is { } value:
                        OnNamedValue(property.Identifier.Text, value, property);
                        break;
                    case ArgumentSyntax { NameColon: { } nameColon } argument:
                        OnNamedValue(nameColon.Name.Identifier.Text, argument.Expression, argument);
                        break;
                }
            }

            foreach (var literal in root.DescendantNodes().OfType<LiteralExpressionSyntax>())
            {
                if (literal.IsKind(SyntaxKind.StringLiteralExpression) && !_handledLiterals.Contains(literal))
                {
                    OnStringLiteral(literal);
                }
            }
        }

        private void OnCreation(SyntaxNode node, string? type, ArgumentListSyntax? arguments)
        {
            var args = arguments?.Arguments ?? default;
            switch (type)
            {
                case "X509Certificate2" or "X509Certificate" when args.Count > 0:
                    CertificateSource(args[0].Expression);
                    CertificatePassword(args, 1);
                    break;
                case "ClientCertificateCredential" when args.Count > 2:
                    CertificatePathLiteral(args[2].Expression);
                    break;
                case "ClientSecretCredential" when args.Count > 2 && IsSecretLiteral(args[2].Expression):
                    Add(HardcodedSecret, "client secret", args[2], "ClientSecretCredential");
                    break;
                case "NetworkCredential" when args.Count > 1 && IsSecretLiteral(args[1].Expression):
                    Add(HardcodedSecret, "password", args[1], "NetworkCredential");
                    break;
                case "AuthenticationHeaderValue" when args.Count > 1 && IsSecretLiteral(args[1].Expression):
                    var scheme = Literal(args[0].Expression);
                    Add(HardcodedSecret, string.Equals(scheme, "Basic", StringComparison.OrdinalIgnoreCase) ? "password" : "token",
                        args[1], "AuthenticationHeaderValue");
                    break;
            }
        }

        private void OnInvocation(InvocationExpressionSyntax invocation)
        {
            var name = SyntaxHelpers.InvokedName(invocation);
            if (name is null)
            {
                return;
            }

            var receiver = SyntaxHelpers.Receiver(invocation)?.ToString() ?? string.Empty;
            var args = invocation.ArgumentList.Arguments;
            var certificateType = receiver.EndsWith("X509Certificate2", StringComparison.Ordinal)
                                  || receiver.EndsWith("X509Certificate", StringComparison.Ordinal)
                                  || receiver.EndsWith("X509CertificateLoader", StringComparison.Ordinal);

            switch (name)
            {
                case "CreateFromPemFile" or "CreateFromEncryptedPemFile" or "CreateFromCertFile" or "CreateFromSignedFile"
                    or "LoadCertificateFromFile" or "LoadPkcs12FromFile" or "LoadPkcs12CollectionFromFile" when certificateType:
                    if (args.Count > 0)
                    {
                        CertificatePathLiteral(args[0].Expression);
                    }

                    if (name is "CreateFromEncryptedPemFile" or "LoadPkcs12FromFile" or "LoadPkcs12CollectionFromFile")
                    {
                        // CreateFromPemFile's second argument is the key file's path, not a password.
                        CertificatePassword(args, 1);
                    }

                    break;
                case "CreateFromEncryptedPem" or "LoadPkcs12" or "LoadPkcs12Collection" when certificateType:
                    CertificatePassword(args, 1);
                    break;
                case "GetManifestResourceStream" when args.Count > 0 && args[0].Expression is LiteralExpressionSyntax resource:
                    // A resource's name, not a path on disk; the embedded file itself is found as a file.
                    _handledLiterals.Add(resource);
                    break;
                case "WithClientSecret" when args.Count > 0 && IsSecretLiteral(args[0].Expression):
                    Add(HardcodedSecret, "client secret", args[0], name);
                    break;
                case "Add" or "TryAddWithoutValidation" when receiver.EndsWith("Headers", StringComparison.Ordinal) && args.Count > 1
                                                            && Literal(args[0].Expression) is { } header && IsSecretLiteral(args[1].Expression):
                    if (HeaderKind(header) is { } kind)
                    {
                        Add(HardcodedSecret, kind, args[1], header);
                    }

                    break;
            }
        }

        private void OnAssignment(AssignmentExpressionSyntax assignment)
        {
            var name = assignment.Left switch
            {
                IdentifierNameSyntax identifier => identifier.Identifier.Text,
                MemberAccessExpressionSyntax member => member.Name.Identifier.Text,
                _ => null,
            };
            if (name is null)
            {
                return;
            }

            // A certificate's path given to a messaging client: RabbitMQ Ssl.CertPath, Kafka SslCertificateLocation.
            if (name is "CertPath" or "SslCertificateLocation" or "SslKeystoreLocation" or "SslKeyLocation")
            {
                CertificatePathLiteral(assignment.Right);
                return;
            }

            OnNamedValue(name, assignment.Right, assignment);
        }

        /// <summary>A value given a name: a variable, a property, an assignment, a named argument.</summary>
        private void OnNamedValue(string name, ExpressionSyntax value, SyntaxNode node)
        {
            if (Literal(value) is not { } literal || string.IsNullOrWhiteSpace(literal)
                || name.Contains("thumbprint", StringComparison.OrdinalIgnoreCase))
            {
                // A thumbprint only names a certificate: not a secret.
                return;
            }

            var isCertificate = CertSegment.IsMatch(name);
            var keyMaterial = Secrets.NamesKeyMaterial(name) && (isCertificate || NamesKeyMaterialWord(name));
            if (!Secrets.IsSensitiveKey(name) && !keyMaterial)
            {
                return;
            }

            if (name.Contains("connectionstring", StringComparison.OrdinalIgnoreCase) || LooksLikeReference(literal) || NamesText(name))
            {
                // A connection string is judged by the literal pass, whatever it is named.
                return;
            }

            if (value is LiteralExpressionSyntax claimed)
            {
                _handledLiterals.Add(claimed);
            }

            if (isCertificate)
            {
                Add(HardcodedCertificate, "certificate password", node, name);
            }
            else
            {
                Add(HardcodedSecret, keyMaterial ? "signing key" : SecretKind(name), node, name);
            }
        }

        private void OnStringLiteral(LiteralExpressionSyntax literal)
        {
            var text = literal.Token.ValueText;
            if (text.Length < 4)
            {
                return;
            }

            if (text.Contains("-----BEGIN", StringComparison.Ordinal)
                && (text.Contains("CERTIFICATE", StringComparison.Ordinal) || text.Contains("PRIVATE KEY", StringComparison.Ordinal)))
            {
                Add(HardcodedCertificate, "certificate text", literal);
            }
            else if (Base64Der.IsMatch(text))
            {
                Add(HardcodedCertificate, "certificate text", literal);
            }
            else if (IsCertificatePath(text))
            {
                Add(HardcodedCertificate, $"certificate path: {Cap(text)}", literal);
            }
            else if (Secrets.LooksLikeConnectionString(text) && Secrets.CarriesPassword(text))
            {
                Add(HardcodedSecret, "connection string password", literal);
            }
        }

        // ---- helpers ----

        /// <summary>The first argument of a certificate constructor: a literal is the certificate file's path;
        /// <c>Convert.FromBase64String("...")</c> on a literal is the certificate's content.</summary>
        private void CertificateSource(ExpressionSyntax expression)
        {
            if (expression is InvocationExpressionSyntax { ArgumentList.Arguments.Count: > 0 } call
                && SyntaxHelpers.InvokedName(call) == "FromBase64String"
                && call.ArgumentList.Arguments[0].Expression is LiteralExpressionSyntax base64
                && base64.IsKind(SyntaxKind.StringLiteralExpression))
            {
                _handledLiterals.Add(base64);
                Add(HardcodedCertificate, "certificate text", base64);
                return;
            }

            if (expression is InvocationExpressionSyntax { ArgumentList.Arguments.Count: > 0 } read
                && SyntaxHelpers.InvokedName(read) is "ReadAllBytes" or "ReadAllBytesAsync" or "OpenRead")
            {
                CertificatePathLiteral(read.ArgumentList.Arguments[0].Expression);
                return;
            }

            CertificatePathLiteral(expression);
        }

        /// <summary>A literal given where a certificate's file path goes: the path is the finding, unless it names a
        /// public certificate (.cer, .crt, .der).</summary>
        private void CertificatePathLiteral(ExpressionSyntax expression)
        {
            if (expression is not LiteralExpressionSyntax literal || !literal.IsKind(SyntaxKind.StringLiteralExpression))
            {
                return;
            }

            _handledLiterals.Add(literal);
            var path = literal.Token.ValueText;
            if (!string.IsNullOrWhiteSpace(path) && !IsPublicCertificate(path))
            {
                Add(HardcodedCertificate, $"certificate path: {Cap(path)}", literal);
            }
        }

        private void CertificatePassword(SeparatedSyntaxList<ArgumentSyntax> args, int index)
        {
            if (args.Count > index && args[index].NameColon is null && IsSecretLiteral(args[index].Expression))
            {
                if (args[index].Expression is LiteralExpressionSyntax literal)
                {
                    _handledLiterals.Add(literal);
                }

                Add(HardcodedCertificate, "certificate password", args[index]);
            }
        }

        private void Add(string signal, string value, SyntaxNode node, string? member = null)
        {
            var (start, end) = SyntaxHelpers.Lines(node);
            var (type, _, enclosing) = SyntaxHelpers.EnclosingMember(node);
            accumulator.Add(signal, SignalCategories.ConfigurationIndicator, SignalTypes.ApiInvocation, value,
                EvidenceSourceTypes.SourceCode, relativePath, ExtractorName, HeuristicConfidence,
                new Evidence { LineStart = start, LineEnd = end, DeclaringType = type, Member = member ?? enclosing });
        }
    }

    // ==== configuration ======================================================================================

    internal static void FromAppSettings(IReadOnlyList<JsonConfigNode> nodes, string relativePath, SignalAccumulator accumulator)
    {
        foreach (var node in nodes)
        {
            if (node.Path.Count == 0 || node.IsVaultReference || node.Kind is JsonTokenType.StartObject or JsonTokenType.StartArray)
            {
                continue;
            }

            var evidence = JsonEvidence(node);
            var underCertificate = node.Path.Any(s => CertSegment.IsMatch(s) && !s.Equals("ClientCertificateMode", StringComparison.OrdinalIgnoreCase));

            if (node.IsConnectionString)
            {
                if (node.CarriesPassword)
                {
                    AddConfig(accumulator, SecretInConfig, $"{node.KeyPath} (connection string password)", relativePath, evidence);
                }

                continue;
            }

            if (underCertificate)
            {
                // A secret-named key's value is never materialised: whether one is written is all that is known.
                var kind = node.IsSensitiveKey
                    ? (node.HasWrittenValue ? "certificate password" : null)
                    : CertificateSetting(node.Name, node.StringValue);
                if (kind is not null)
                {
                    AddConfig(accumulator, CertInConfig, kind == "certificate path"
                        ? $"certificate path: {Cap(node.StringValue!)} ({node.KeyPath})"
                        : $"{kind}: {node.KeyPath}", relativePath, evidence);
                }
            }
            else if ((node.IsSensitiveKey && node.HasWrittenValue)
                     // Key material outside a secret-named section: Jwt:SigningKey, DataProtection:EncryptionKey.
                     || (!node.IsSensitiveKey && Secrets.NamesKeyMaterial(node.Name) && NamesKeyMaterialWord(node.Name)
                         && Secrets.IsWrittenValue(node.StringValue)))
            {
                AddConfig(accumulator, SecretInConfig, node.KeyPath, relativePath, evidence);
            }
        }
    }

    /// <summary>What a setting under a certificate section holds, when it is unsafe: the certificate's content, its
    /// password, or its file's path. Null for anything else (a name, a flag, a thumbprint, a store, a public
    /// certificate's path, an empty value or a placeholder).</summary>
    private static string? CertificateSetting(string name, string? value)
    {
        if (!Secrets.IsWrittenValue(value))
        {
            return null;
        }

        if (value!.Contains("-----BEGIN", StringComparison.Ordinal) || Base64Der.IsMatch(value)
            || (name.Contains("base64", StringComparison.OrdinalIgnoreCase) && value.Length > 20))
        {
            return "certificate text";
        }

        if (Secrets.NamesKeyMaterial(name) || name.Contains("password", StringComparison.OrdinalIgnoreCase)
            || name.Contains("pwd", StringComparison.OrdinalIgnoreCase) || name.Contains("passphrase", StringComparison.OrdinalIgnoreCase))
        {
            return "certificate password";
        }

        return HasPrivateKeyExtension(value) && !value.Contains('\n') ? "certificate path" : null;
    }

    internal static void FromXmlConfig(XDocument document, string relativePath, SignalAccumulator accumulator)
    {
        if (document.Root is not { } root)
        {
            return;
        }

        foreach (var element in root.DescendantsAndSelf())
        {
            var local = element.Name.LocalName;
            var evidence = XmlEvidence(element);

            if (local == "machineKey")
            {
                if (HasExplicitKey(element, "validationKey") || HasExplicitKey(element, "decryptionKey"))
                {
                    AddConfig(accumulator, SecretInConfig, "machineKey", relativePath, evidence);
                }

                continue;
            }

            // <connectionStrings><add name="X" connectionString="..."/>: only one carrying a password.
            if (local == "add" && element.Parent?.Name.LocalName == "connectionStrings")
            {
                if (Secrets.CarriesPassword((string?)element.Attribute("connectionString") ?? ""))
                {
                    AddConfig(accumulator, SecretInConfig, $"connectionStrings: {(string?)element.Attribute("name")} (connection string password)",
                        relativePath, evidence);
                }

                continue;
            }

            // <appSettings><add key="X" value="..."/>: the key names a secret or a certificate setting.
            if (local == "add" && (string?)element.Attribute("key") is { Length: > 0 } key && element.Attribute("value") is { } valueAttribute)
            {
                if (CertSegment.IsMatch(key))
                {
                    var kind = Secrets.IsSensitiveKey(key)
                        ? (Secrets.IsWrittenValue(valueAttribute.Value) ? "certificate password" : null)
                        : CertificateSetting(key, valueAttribute.Value);
                    if (kind is not null)
                    {
                        AddConfig(accumulator, CertInConfig, kind == "certificate path"
                            ? $"certificate path: {Cap(valueAttribute.Value)} (appSettings: {key})"
                            : $"{kind}: appSettings: {key}", relativePath, evidence);
                    }
                }
                else if (Secrets.IsSensitiveKey(key) && Secrets.IsWrittenValue(valueAttribute.Value))
                {
                    AddConfig(accumulator, SecretInConfig, $"appSettings: {key}", relativePath, evidence);
                }

                continue;
            }

            // Any other attribute named like a secret, with a value written in it: <network password="..."/>.
            foreach (var attribute in element.Attributes())
            {
                var attributeName = attribute.Name.LocalName;
                if (attributeName.Equals("connectionString", StringComparison.OrdinalIgnoreCase)
                    || !Secrets.IsSensitiveKey(attributeName) || !Secrets.IsWrittenValue(attribute.Value))
                {
                    continue;
                }

                AddConfig(accumulator, SecretInConfig, $"{local} {attributeName}", relativePath, evidence);
            }
        }
    }

    /// <summary>A machineKey key written out, not generated. The key itself is never kept: only whether it starts
    /// with AutoGenerate.</summary>
    private static bool HasExplicitKey(XElement element, string attribute) =>
        (string?)element.Attribute(attribute) is { Length: > 0 } key && !key.StartsWith("AutoGenerate", StringComparison.OrdinalIgnoreCase);

    // ==== files ==============================================================================================

    private static void FromFile(string filePath, string relativePath, SignalAccumulator accumulator)
    {
        var fileName = Path.GetFileName(filePath);
        var extension = Path.GetExtension(fileName).ToLowerInvariant();

        if (PrivateKeyFileNames.Contains(fileName))
        {
            AddFile(accumulator, CertificateFile, "private key", relativePath, null);
            return;
        }

        if (PrivateKeyExtensions.Contains(extension))
        {
            // A .pem is a certificate, a key or both: only one holding a private key is a finding; a .key holding a
            // public key only is not. Read only for those markers; nothing of it is kept.
            var holdsPrivateKey = true;
            if (extension is ".pem" or ".key")
            {
                var text = File.ReadAllText(filePath);
                holdsPrivateKey = PemPrivateKey.IsMatch(text)
                                  || (extension == ".key" && !text.Contains("PUBLIC KEY-----", StringComparison.Ordinal));
            }

            if (holdsPrivateKey && !IsPublicCertificate(fileName))
            {
                AddFile(accumulator, CertificateFile, extension, relativePath, null);
            }

            return;
        }

        if (IsEnvFile(fileName))
        {
            KeyValueLines(filePath, relativePath, accumulator, "env file");
        }
        else if (IsComposeFile(fileName))
        {
            KeyValueLines(filePath, relativePath, accumulator, "docker-compose");
        }
        else if (fileName.EndsWith(".pubxml", StringComparison.OrdinalIgnoreCase) || fileName.EndsWith(".pubxml.user", StringComparison.OrdinalIgnoreCase))
        {
            var document = XDocument.Parse(File.ReadAllText(filePath), LoadOptions.SetLineInfo);
            foreach (var element in document.Descendants().Where(e => !e.HasElements && Secrets.IsSensitiveKey(e.Name.LocalName)
                                                                      && Secrets.IsWrittenValue(e.Value)))
            {
                AddFile(accumulator, SecretFileEntry, $"publish profile: {element.Name.LocalName}", relativePath, XmlEvidence(element));
            }
        }
        else if (fileName.Equals("nuget.config", StringComparison.OrdinalIgnoreCase))
        {
            var document = XDocument.Parse(File.ReadAllText(filePath), LoadOptions.SetLineInfo);
            foreach (var add in document.Descendants().Where(e => e.Name.LocalName == "add"
                                                               && e.Ancestors().Any(a => a.Name.LocalName == "packageSourceCredentials")))
            {
                var key = (string?)add.Attribute("key") ?? "";
                if (key is "ClearTextPassword" or "Password" && Secrets.IsWrittenValue((string?)add.Attribute("value")))
                {
                    var source = add.Parent?.Name.LocalName ?? "source";
                    AddFile(accumulator, SecretFileEntry, $"nuget.config: {source}/{key}", relativePath, XmlEvidence(add));
                }
            }
        }
    }

    private static readonly Regex KeyValueLine = new(
        @"^\s*(?:-\s*)?[""']?(?<key>[A-Za-z_][A-Za-z0-9_.]*)[""']?\s*(?<sep>[:=])\s*(?<value>.*)$", RegexOptions.CultureInvariant);

    /// <summary><c>KEY=value</c> lines (.env) or compose <c>environment</c> entries (<c>- KEY=value</c>,
    /// <c>KEY: value</c>) whose key names a secret and whose value is written, not a <c>${VARIABLE}</c>
    /// substitution. Only the key is kept. A certificate's password is a certificate finding.</summary>
    private static void KeyValueLines(string filePath, string relativePath, SignalAccumulator accumulator, string kind)
    {
        var lines = File.ReadAllLines(filePath);
        for (var i = 0; i < lines.Length; i++)
        {
            var line = lines[i];
            if (line.TrimStart().StartsWith('#'))
            {
                continue;
            }

            var match = KeyValueLine.Match(line);
            if (!match.Success)
            {
                continue;
            }

            var key = match.Groups["key"].Value;
            var value = match.Groups["value"].Value.Trim().Trim('"', '\'');
            if (!Secrets.IsSensitiveKey(key) || !Secrets.IsWrittenValue(value) || value.StartsWith('$'))
            {
                continue;
            }

            var evidence = new Evidence { LineStart = i + 1, LineEnd = i + 1 };
            if (CertSegment.IsMatch(key))
            {
                AddConfig(accumulator, CertInConfig, $"certificate password: {kind}: {key}", relativePath, evidence);
            }
            else
            {
                AddFile(accumulator, SecretFileEntry, $"{kind}: {key}", relativePath, evidence);
            }
        }
    }

    private static bool IsEnvFile(string fileName)
    {
        var lower = fileName.ToLowerInvariant();
        if (lower.EndsWith(".example") || lower.EndsWith(".sample") || lower.EndsWith(".template") || lower.EndsWith(".dist"))
        {
            return false;
        }

        return lower == ".env" || lower.StartsWith(".env.") || lower.EndsWith(".env");
    }

    private static bool IsComposeFile(string fileName)
    {
        var lower = fileName.ToLowerInvariant();
        return (lower.StartsWith("docker-compose") || lower.StartsWith("compose")) && (lower.EndsWith(".yml") || lower.EndsWith(".yaml"));
    }

    // ==== shared helpers =====================================================================================

    private static void AddConfig(SignalAccumulator accumulator, string signal, string value, string relativePath, Evidence evidence) =>
        accumulator.Add(signal, SignalCategories.ConfigurationIndicator, SignalTypes.ConfigElement, Cap(value),
            EvidenceSourceTypes.Configuration, relativePath, ExtractorName, evidence: evidence);

    private static void AddFile(SignalAccumulator accumulator, string signal, string value, string relativePath, Evidence? evidence) =>
        accumulator.Add(signal, SignalCategories.FileIndicator, signal == CertificateFile ? SignalTypes.FilePresence : SignalTypes.ConfigElement,
            Cap(value), EvidenceSourceTypes.FileStructure, relativePath, ExtractorName, evidence: evidence);

    private static Evidence JsonEvidence(JsonConfigNode node) => new()
    {
        LineStart = node.Line,
        LineEnd = node.Line,
        SnippetHash = Hashing.Sha256Hex(node.KeyPath),
    };

    private static Evidence XmlEvidence(XElement element)
    {
        var line = ((IXmlLineInfo)element).HasLineInfo() ? ((IXmlLineInfo)element).LineNumber : (int?)null;
        return new Evidence { LineStart = line, LineEnd = line };
    }

    private static string Cap(string value) => value.Length <= MaxValueLength ? value : value[..MaxValueLength];

    private static string? Literal(ExpressionSyntax? expression) => SyntaxHelpers.StringValue(expression);

    private static bool HasPrivateKeyExtension(string value) =>
        PrivateKeyExtensions.Any(e => value.EndsWith(e, StringComparison.OrdinalIgnoreCase));

    /// <summary>A public certificate or key, safe to be public: a .cer / .crt / .der / .p7b file, or a file whose
    /// name says it is public (public.key, server-public.pem).</summary>
    private static bool IsPublicCertificate(string path) =>
        new[] { ".cer", ".crt", ".der", ".p7b", ".p7c" }.Any(e => path.EndsWith(e, StringComparison.OrdinalIgnoreCase))
        || path.Replace('\\', '/').Split('/').Last().Contains("public", StringComparison.OrdinalIgnoreCase);

    /// <summary>A literal that reads as a private-key certificate file's path: such an extension after a name, no
    /// wildcard or format hole, and a colon only as a drive letter.</summary>
    private static bool IsCertificatePath(string text)
    {
        if (!HasPrivateKeyExtension(text) || IsPublicCertificate(text) || text.Contains('\n') || text.Contains('*') || text.Contains('{'))
        {
            return false;
        }

        var name = Path.GetFileNameWithoutExtension(text.Replace('\\', '/').Split('/').Last());
        if (name.Length == 0)
        {
            return false;
        }

        var colon = text.IndexOf(':');
        return colon < 0 || (colon == 1 && DriveLetter.IsMatch(text) && text.IndexOf(':', 2) < 0);
    }

    /// <summary>A non-empty string literal that could be a secret: not a reference to one (a vault reference, a
    /// configuration key, an environment variable's or header's name, a placeholder) and not a sentence.</summary>
    private static bool IsSecretLiteral(ExpressionSyntax expression) =>
        Literal(expression) is { } value && !LooksLikeReference(value);

    private static bool LooksLikeReference(string value)
    {
        var text = value.Trim();
        return text.Length < 4
               || !Secrets.IsWrittenValue(text)
               || ConfigKeyPath.IsMatch(text)
               || EnvironmentName.IsMatch(text)
               || HeaderName.IsMatch(text)
               || text.StartsWith('<') || text.StartsWith('[')
               || text.Count(c => c == ' ') >= 3
               // A name, not a value: "password", "AccessToken", "client_secret".
               || (IdentifierOnly.IsMatch(text) && Secrets.IsSensitiveKey(text));
    }

    private static bool NamesText(string name)
    {
        var words = NameWords.Matches(name);
        return words.Count > 1 && TextLastWords.Contains(words[^1].Value);
    }

    private static bool NamesKeyMaterialWord(string name) =>
        NameWords.Matches(name).Any(w => KeyMaterialWords.Contains(w.Value));

    private static string SecretKind(string name)
    {
        var lower = name.ToLowerInvariant();
        return lower switch
        {
            _ when lower.Contains("password") || lower.Contains("pwd") => "password",
            _ when lower.Contains("apikey") || lower.Contains("api_key") => "api key",
            _ when lower.Contains("token") => "token",
            _ when lower.Contains("secret") && lower.Contains("client") => "client secret",
            _ when lower.Contains("accountkey") || lower.Contains("sharedaccesskey") => "storage key",
            _ when lower.Contains("credential") => "credential",
            _ => "secret",
        };
    }

    private static string? HeaderKind(string header)
    {
        var lower = header.ToLowerInvariant();
        return lower switch
        {
            "authorization" => "token",
            _ when lower.Contains("token") => "token",
            _ when lower.Contains("key") || lower.Contains("subscription") => "api key",
            _ when lower.Contains("secret") || lower.Contains("password") => "secret",
            _ => null,
        };
    }
}
