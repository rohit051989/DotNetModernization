using System.Text;
using System.Text.Json;

namespace Fingerprinting.Analysis;

/// <summary>
/// Which configuration files step 3 reads. <c>appsettings*.json</c> covers
/// the environment variants (<c>appsettings.Development.json</c>,
/// <c>appsettings.DEV.json</c>) that an exact <c>appsettings.json</c> match
/// used to miss — they carry the same connection strings, sinks and paths.
/// </summary>
public static class ConfigFileNames
{
    public static bool IsAppSettings(string fileName) =>
        fileName.StartsWith("appsettings", StringComparison.OrdinalIgnoreCase)
        && fileName.EndsWith(".json", StringComparison.OrdinalIgnoreCase);

    public static bool IsXmlConfig(string fileName) =>
        string.Equals(fileName, "web.config", StringComparison.OrdinalIgnoreCase)
        || string.Equals(fileName, "app.config", StringComparison.OrdinalIgnoreCase);
}

/// <summary>One JSON value in an appsettings file, flattened with its path
/// and the line it sits on.</summary>
public sealed record JsonConfigNode
{
    /// <summary>Property names, and array indices as "0", "1"… — the same
    /// segments .NET configuration uses.</summary>
    public required IReadOnlyList<string> Path { get; init; }

    public required int Line { get; init; }

    public required JsonTokenType Kind { get; init; }

    /// <summary>The string value, or null when the node is not a string or
    /// is secret-bearing. Never populated for a connection string or
    /// anything under a sensitive key — the walker does not materialise
    /// those (Part G).</summary>
    public string? StringValue { get; init; }

    /// <summary>The node is a secret: a sensitive key's leaf, recorded by its full path (registry 1.12.0), or a
    /// sensitive section with no secret leaf under it. Its value is never kept.</summary>
    public bool IsSensitiveKey { get; init; }

    /// <summary>Registry 1.12.0: the value is an Enterprise.Vault reference (<c>vault:&lt;name&gt;</c>), resolved
    /// at run time by <c>AddEnterpriseVaultSecrets</c>: the file holds a reference, not the secret.</summary>
    public bool IsVaultReference { get; init; }

    /// <summary>Registry 1.15.0, a sensitive key's leaf only: a value is written (not empty, not a vault reference,
    /// not a placeholder). The verdict of <see cref="Secrets.IsWrittenValue"/>; the value is not kept.</summary>
    public bool HasWrittenValue { get; init; }

    /// <summary>Registry 1.15.0, only meaningful when <see cref="IsConnectionString"/>: the connection string
    /// carries a password (<see cref="Secrets.CarriesPassword"/>). The string is not kept.</summary>
    public bool CarriesPassword { get; init; }

    /// <summary>A direct child of a <c>ConnectionStrings</c> section.</summary>
    public bool IsConnectionString { get; init; }

    /// <summary>Only meaningful when <see cref="IsConnectionString"/>: the
    /// verdict of <see cref="Secrets.UsesWindowsAuthentication"/>. The
    /// string it was computed from is not kept.</summary>
    public bool UsesWindowsAuthentication { get; init; }

    /// <summary>Only meaningful when <see cref="IsConnectionString"/>: the
    /// facts <see cref="Secrets.ReadConnectionFacts"/> keeps (host, port,
    /// provider, kind of authentication). Nothing else of the string.</summary>
    public ConnectionFacts? ConnectionFacts { get; init; }

    public string Name => Path.Count == 0 ? string.Empty : Path[^1];

    /// <summary>Colon-separated key path, e.g. <c>Serilog:WriteTo:0:Name</c>.</summary>
    public string KeyPath => string.Join(':', Path);
}

/// <summary>
/// Reads an appsettings file with <see cref="Utf8JsonReader"/> so every node
/// carries a line number — <see cref="JsonDocument"/> exposes none, which is
/// why appsettings evidence used to have no line spans. Walks arrays as well
/// as objects (Serilog's <c>WriteTo</c> is an array). Comments and trailing
/// commas are accepted, as .NET's configuration loader accepts them.
///
/// Secrets are handled here, structurally: a sensitive key's subtree is
/// skipped unread, and a connection string's value is read only to be handed
/// to <see cref="Secrets.UsesWindowsAuthentication"/> and then dropped.
/// </summary>
public static class JsonConfigWalker
{
    private static readonly JsonReaderOptions ReaderOptions = new()
    {
        CommentHandling = JsonCommentHandling.Skip,
        AllowTrailingCommas = true,
    };

    public static IReadOnlyList<JsonConfigNode> Walk(string filePath) => WalkBytes(File.ReadAllBytes(filePath));

    /// <summary>The same walk over text in memory — for tests.</summary>
    public static IReadOnlyList<JsonConfigNode> WalkText(string text) => WalkBytes(Encoding.UTF8.GetBytes(text));

    private static IReadOnlyList<JsonConfigNode> WalkBytes(byte[] content)
    {
        var bytes = content.AsSpan();
        var bom = Encoding.UTF8.Preamble;
        if (bytes.StartsWith(bom))
        {
            bytes = bytes[bom.Length..];
        }

        var lines = new LineMap(bytes);
        var reader = new Utf8JsonReader(bytes, ReaderOptions);
        var nodes = new List<JsonConfigNode>();

        if (reader.Read())
        {
            ReadValue(ref reader, [], lines.LineOf(reader.TokenStartIndex), underConnectionStrings: false, nodes, lines);
        }

        return nodes;
    }

    private static void ReadValue(
        ref Utf8JsonReader reader, List<string> path, int line, bool underConnectionStrings,
        List<JsonConfigNode> nodes, LineMap lines)
    {
        var name = path.Count == 0 ? string.Empty : path[^1];

        if (underConnectionStrings)
        {
            // A connection string: the one permitted read, straight into the
            // Windows-auth check, never into the node.
            var connectionString = reader.TokenType == JsonTokenType.String ? reader.GetString() ?? string.Empty : null;
            var windowsAuth = connectionString is not null && Secrets.UsesWindowsAuthentication(connectionString);
            nodes.Add(new JsonConfigNode
            {
                Path = [.. path], Line = line, Kind = reader.TokenType,
                IsConnectionString = true, UsesWindowsAuthentication = windowsAuth,
                CarriesPassword = connectionString is not null && Secrets.CarriesPassword(connectionString),
                IsVaultReference = connectionString is not null && Secrets.IsVaultReference(connectionString),
                ConnectionFacts = connectionString is null ? null : Secrets.ReadConnectionFacts(connectionString),
            });
            reader.Skip();
            return;
        }

        var isConnectionStringsSection = string.Equals(name, "ConnectionStrings", StringComparison.OrdinalIgnoreCase)
            && reader.TokenType == JsonTokenType.StartObject;

        if (!isConnectionStringsSection && path.Count > 0 && Secrets.IsSensitiveKey(name))
        {
            ReadSensitive(ref reader, path, line, nodes, lines);
            return;
        }

        switch (reader.TokenType)
        {
            case JsonTokenType.StartObject:
                nodes.Add(new JsonConfigNode { Path = [.. path], Line = line, Kind = JsonTokenType.StartObject });
                while (reader.Read() && reader.TokenType == JsonTokenType.PropertyName)
                {
                    var propertyName = reader.GetString() ?? string.Empty;
                    var propertyLine = lines.LineOf(reader.TokenStartIndex);
                    reader.Read();
                    path.Add(propertyName);
                    ReadValue(ref reader, path, propertyLine, isConnectionStringsSection, nodes, lines);
                    path.RemoveAt(path.Count - 1);
                }
                break;

            case JsonTokenType.StartArray:
                nodes.Add(new JsonConfigNode { Path = [.. path], Line = line, Kind = JsonTokenType.StartArray });
                var index = 0;
                while (reader.Read() && reader.TokenType != JsonTokenType.EndArray)
                {
                    path.Add(index.ToString(System.Globalization.CultureInfo.InvariantCulture));
                    ReadValue(ref reader, path, lines.LineOf(reader.TokenStartIndex), underConnectionStrings: false, nodes, lines);
                    path.RemoveAt(path.Count - 1);
                    index++;
                }
                break;

            case JsonTokenType.String:
                var text = reader.GetString();
                nodes.Add(new JsonConfigNode
                {
                    Path = [.. path], Line = line, Kind = JsonTokenType.String, StringValue = text,
                    IsVaultReference = text is not null && Secrets.IsVaultReference(text),
                });
                break;

            default:
                nodes.Add(new JsonConfigNode { Path = [.. path], Line = line, Kind = reader.TokenType });
                break;
        }
    }

    /// <summary>
    /// A sensitive key's value (registry 1.12.0). A leaf is recorded by its own full path. A section is walked, and
    /// each leaf under it that holds the secret is recorded by its full path: one named as a secret, one whose name
    /// ends in <c>Key</c> (<c>Token:SigningKey</c>), or a vault reference. Other leaves under it (<c>Token:Issuer</c>,
    /// <c>Token:ClockSkewSeconds</c>) are passed over, their values discarded. A section with no such leaf is
    /// recorded itself. A value is read only to see whether it is a vault reference, and is never kept.
    /// </summary>
    private static void ReadSensitive(ref Utf8JsonReader reader, List<string> path, int line, List<JsonConfigNode> nodes, LineMap lines)
    {
        if (reader.TokenType is not (JsonTokenType.StartObject or JsonTokenType.StartArray))
        {
            nodes.Add(SensitiveLeaf(ref reader, path, line));
            return;
        }

        var before = nodes.Count;
        ReadSensitiveSection(ref reader, path, nodes, lines);
        if (nodes.Count == before)
        {
            nodes.Add(new JsonConfigNode { Path = [.. path], Line = line, Kind = JsonTokenType.StartObject, IsSensitiveKey = true });
        }
    }

    private static void ReadSensitiveSection(ref Utf8JsonReader reader, List<string> path, List<JsonConfigNode> nodes, LineMap lines)
    {
        var isArray = reader.TokenType == JsonTokenType.StartArray;
        var index = 0;
        while (reader.Read() && reader.TokenType is not (JsonTokenType.EndObject or JsonTokenType.EndArray))
        {
            string member;
            int memberLine;
            if (isArray)
            {
                member = index++.ToString(System.Globalization.CultureInfo.InvariantCulture);
                memberLine = lines.LineOf(reader.TokenStartIndex);
            }
            else
            {
                member = reader.GetString() ?? string.Empty;
                memberLine = lines.LineOf(reader.TokenStartIndex);
                reader.Read();
            }

            path.Add(member);
            if (reader.TokenType is JsonTokenType.StartObject or JsonTokenType.StartArray)
            {
                ReadSensitiveSection(ref reader, path, nodes, lines);
            }
            else if (reader.TokenType == JsonTokenType.String
                     && (Secrets.IsSensitiveKey(member) || Secrets.NamesKeyMaterial(member) || Secrets.IsVaultReference(reader.GetString() ?? "")))
            {
                nodes.Add(SensitiveLeaf(ref reader, path, memberLine));
            }

            path.RemoveAt(path.Count - 1);
        }
    }

    private static JsonConfigNode SensitiveLeaf(ref Utf8JsonReader reader, List<string> path, int line)
    {
        var text = reader.TokenType == JsonTokenType.String ? reader.GetString() : null;
        var vault = text is not null && Secrets.IsVaultReference(text);
        return new JsonConfigNode
        {
            Path = [.. path], Line = line, Kind = reader.TokenType, IsSensitiveKey = !vault, IsVaultReference = vault,
            HasWrittenValue = Secrets.IsWrittenValue(text),
        };
    }

    /// <summary>Byte offset to 1-based line number.</summary>
    private sealed class LineMap
    {
        private readonly List<long> _lineStarts = [0];

        public LineMap(ReadOnlySpan<byte> bytes)
        {
            for (var i = 0; i < bytes.Length; i++)
            {
                if (bytes[i] == (byte)'\n')
                {
                    _lineStarts.Add(i + 1);
                }
            }
        }

        public int LineOf(long offset)
        {
            var index = _lineStarts.BinarySearch(offset);
            return (index >= 0 ? index : ~index - 1) + 1;
        }
    }
}
