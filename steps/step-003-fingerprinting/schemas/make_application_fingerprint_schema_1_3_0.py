"""Write application-fingerprint 1.3.0, adding the credential signal names."""
from pathlib import Path

here = Path(__file__).parent
schema = (here / "application-fingerprint-1.2.0.schema.json").read_text(encoding="utf-8")
schema = schema.replace("application-fingerprint-1.2.0.schema.json", "application-fingerprint-1.3.0.schema.json")
schema = schema.replace("application-fingerprint@1.2.0", "application-fingerprint@1.3.0")
schema = schema.replace('"const": "1.2.0"', '"const": "1.3.0"')
(here / "application-fingerprint-1.3.0.schema.json").write_text(schema, encoding="utf-8")
