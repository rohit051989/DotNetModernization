"""Writes outbound-invocation-inventory-1.6.0.schema.json from 1.5.0.

1.6.0 (additive), 29-ENTRY-POINT-AND-OUTBOUND-INVENTORIES.md "Inbound operations -> backend calls":
an entry point records the methods walked from its handler, whether or not they reach an
outbound call site, so the UI can draw A -> B -> C for an operation that calls no database,
SOAP or REST service.
- entryPointBackend: flow (one flowEdge per method walked, at most 40) and flowTruncated.
- flowEdge: via (handler first, this method last) and depth.
Both are optional, so a 1.5.0 artifact still reads.
Run from this folder:  python make_outbound_schema_1_6_0.py
"""
import json
from pathlib import Path

HERE = Path(__file__).parent
schema = json.loads((HERE / "outbound-invocation-inventory-1.5.0.schema.json").read_text(encoding="utf-8"))

schema["$id"] = schema["$id"].replace("1.5.0", "1.6.0")
schema["title"] = schema["title"].replace("1.5.0", "1.6.0")
schema["properties"]["artifactVersion"] = {"const": "1.6.0"}

schema["$defs"]["flowEdge"] = {
    "type": "object",
    "additionalProperties": False,
    "required": ["via", "depth"],
    "properties": {
        "via": {
            "type": "array",
            "items": {"type": "string"},
            "description": "The methods walked, handler first and this method last; its parent is the path without the last hop.",
        },
        "depth": {"type": "integer", "minimum": 1},
    },
}
backend = schema["$defs"]["entryPointBackend"]["properties"]
backend["flow"] = {
    "type": "array",
    "maxItems": 40,
    "items": {"$ref": "#/$defs/flowEdge"},
    "description": "The methods walked from the handler (shortest path to each), whether or not they reach a call site.",
}
backend["flowTruncated"] = {"type": "boolean", "description": "More methods were walked than flow holds."}

out = HERE / "outbound-invocation-inventory-1.6.0.schema.json"
out.write_text(json.dumps(schema, indent=2, ensure_ascii=True) + "\n", encoding="utf-8")
print(f"wrote {out.name}")
