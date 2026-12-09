"""Writes signal-registry-1.18.0.json from 1.17.0.

1.18.0 (additive), secrets and X509 certificates kept where anyone reading the repository can see them
(CredentialExtractor):
- HARDCODED_SECRET, HARDCODED_CERTIFICATE: written in C# code;
- SECRET_IN_CONFIG, CERT_IN_CONFIG: written in appsettings*.json, web.config, app.config or a Web Deploy
  SetParameters file;
- CERTIFICATE_FILE, SECRET_FILE_ENTRY: a private-key certificate file in the repository, a secret in .env,
  docker-compose, a publish profile or nuget.config.
Safe places are never reported: a vault: reference, an environment variable read, a ${VAR} placeholder, an empty
value, a public certificate, a thumbprint or the Windows certificate store. Part G: a secret's value is never kept.
Run from this folder:  python make_signal_registry_1_18_0.py
"""
import json
from pathlib import Path

HERE = Path(__file__).parent
registry = json.loads((HERE / "signal-registry-1.17.0.json").read_text(encoding="utf-8"))
registry["registry_version"] = "1.18.0"

EXTRACTOR = "CredentialExtractor"
SAFE = (" Not reported: a vault: reference, a ${VAR} placeholder or an empty value. The value is read only to answer"
        " yes or no and is never kept (Part G).")


def signal(name, category, signal_type, description, value_semantics):
    return {"name": name, "category": category, "type": signal_type, "description": description,
            "extractor": EXTRACTOR, "evidence_kind": "FILE", "value_semantics": value_semantics}


registry["signals"] += [
    signal("HARDCODED_SECRET", "CONFIGURATION_INDICATOR", "API_INVOCATION",
           "A secret written in C# code: a string literal given to a name matching the sensitive-key pattern "
           "(password, pwd, secret, token, apikey, credential, accountkey ...) or naming key material (SigningKey, "
           "EncryptionKey, PrivateKey ...), a NetworkCredential password, a ClientSecretCredential / WithClientSecret "
           "client secret, an AuthenticationHeaderValue parameter or an Authorization / API-key header, or a "
           "connection string carrying a password. References (vault:..., a configuration key path, an environment "
           "variable's name, a placeholder) and sentences are not secrets. A certificate's password is "
           "HARDCODED_CERTIFICATE.",
           "the kind: 'password', 'api key', 'token', 'client secret', 'secret', 'storage key', 'signing key', "
           "'credential' or 'connection string password'; the name it is given is the evidence's member. The value "
           "is never kept. Syntax heuristic: confidence 0.8."),
    signal("HARDCODED_CERTIFICATE", "CONFIGURATION_INDICATOR", "API_INVOCATION",
           "An X509 certificate written into C# code: PEM text (-----BEGIN CERTIFICATE----- / PRIVATE KEY) or base64 "
           "DER content in a string literal, a literal certificate or private-key password, or a literal path to a "
           "private-key certificate file (.pfx, .p12, .pem, .key, .jks) given to X509Certificate2, "
           "X509Certificate2.CreateFromPemFile, X509CertificateLoader, ClientCertificateCredential, RabbitMQ "
           "Ssl.CertPath or Kafka SslCertificateLocation. Not reported: a thumbprint, a public certificate (.cer, "
           ".crt, .der) or an embedded resource's name.",
           "'certificate text', 'certificate password', or 'certificate path: <path>' (a path is not a secret and is "
           "kept). The content and password are never kept. Syntax heuristic: confidence 0.8."),
    signal("SECRET_IN_CONFIG", "CONFIGURATION_INDICATOR", "CONFIG_ELEMENT",
           "A secret written in appsettings*.json, web.config, app.config or a Web Deploy SetParameters file: a key "
           "matching the sensitive-key pattern with a value written in it, a connection string carrying a password, "
           "an appSettings <add key> naming a secret, an attribute named like a secret (<network password=...>), or "
           "an ASP.NET <machineKey> with explicit keys. Keys under a certificate section are CERT_IN_CONFIG." + SAFE,
           "the key's configuration path (Smtp:Password), 'appSettings: <key>', '<element> <attribute>', "
           "'<path> (connection string password)', 'machineKey', or a SetParameters parameter's name; one row per key "
           "per file, located at its line."),
    signal("CERT_IN_CONFIG", "CONFIGURATION_INDICATOR", "CONFIG_ELEMENT",
           "An X509 certificate written in configuration: under a certificate section (Certificates, *Certificate*, "
           "Cert*, X509, Pfx) of appsettings*.json, an appSettings <add key> naming a certificate, a SetParameters "
           "parameter, or a .env / docker-compose entry: the certificate's content (PEM or base64), its password, or "
           "the path of a private-key certificate file (Kestrel:Certificates:Default:Path). Not reported: a "
           "thumbprint, a store, a certificate's name or a public certificate's path." + SAFE,
           "'certificate text: <key>', 'certificate password: <key>', or 'certificate path: <path> (<key>)'; one row "
           "per key per file, located at its line."),
    signal("CERTIFICATE_FILE", "FILE_INDICATOR", "FILE_PRESENCE",
           "A private-key certificate file kept in the repository: .pfx, .p12, .key, .jks, .keystore, a .pem holding "
           "a PRIVATE KEY, or an SSH private key (id_rsa, id_dsa, id_ecdsa, id_ed25519). Public certificates (.cer, "
           ".crt, .der, .p7b) are not reported. Project-level inside a project directory, repository-level elsewhere.",
           "the file's extension, or 'private key'."),
    signal("SECRET_FILE_ENTRY", "FILE_INDICATOR", "CONFIG_ELEMENT",
           "A secret written in a repository file other than appsettings / web.config: a .env file's KEY=value, a "
           "docker-compose environment entry, a publish profile (.pubxml) password, or a nuget.config "
           "packageSourceCredentials password. Only keys matching the sensitive-key pattern; a certificate's password "
           "is CERT_IN_CONFIG. Project-level inside a project directory, repository-level elsewhere." + SAFE,
           "'<kind>: <key name>' (env file, docker-compose, publish profile, nuget.config), located at its line."),
]

out = HERE / "signal-registry-1.18.0.json"
out.write_text(json.dumps(registry, indent=2, ensure_ascii=True) + "\n", encoding="utf-8")
print(f"wrote {out.name}: {len(registry['signals'])} signals")
