"""Writes code-analysis-1.1.0.schema.json — the code-analysis step (38-UNUSED-CODE-AND-VULNERABILITY-ANALYSIS.md Part G).

1.1.0 adds, for the security pass (phase 2): per project securityNotCheckedReason, and the summary's
securityFindingCount, securityNotCheckedCount, alreadyReportedCount and securityDroppedCount; and
each dropped finding's pass. Everything else is as in 1.0.0.

Run from this folder:  python make_code_analysis_schema_1_1_0.py
"""
import json
from pathlib import Path

HERE = Path(__file__).parent

NULLABLE_STRING = {"type": ["string", "null"]}
STRINGS = {"type": "array", "items": {"type": "string"}}
COUNT = {"type": "integer", "minimum": 0}
LINE = {"type": "integer", "minimum": 1}


def obj(properties: dict, required: list | None = None) -> dict:
    return {"type": "object", "additionalProperties": False, "required": required or list(properties), "properties": properties}


warning = obj({"code": {"type": "string"}, "message": {"type": "string"}, "severity": {"enum": ["info", "warning", "error"]}})

# One finding kept after the false-alarm filter (Part D) and, for the security pass, the de-duplication (Part E1).
finding = obj({
    "ruleId": {"type": "string", "minLength": 1},
    "signal": NULLABLE_STRING,
    "pass": {"enum": ["unused_code", "security"]},
    "severity": {"enum": ["info", "warning", "error"]},
    "path": {"type": "string", "minLength": 1},
    "line": LINE,
    "column": LINE,
    "member": NULLABLE_STRING,
    "message": {"type": "string", "minLength": 1},
})

# One finding dropped, with the reason (Part D: false alarm; Part E1: already reported by the platform).
dropped = obj({
    "ruleId": {"type": "string", "minLength": 1},
    "path": {"type": "string", "minLength": 1},
    "line": LINE,
    "member": NULLABLE_STRING,
    "reason": {"enum": ["false_alarm", "already_reported"]},
    "detail": {"type": "string", "minLength": 1},
    "pass": {"enum": ["unused_code", "security"]},
})

# Part B2: every project ends in exactly one status; not_checked always carries its reason.
project = {
    **obj({
        "projectId": {"type": ["string", "null"], "format": "uuid"},
        "path": {"type": "string", "minLength": 1},
        "language": {"enum": ["csharp", "visual_basic", "other"]},
        "status": {"enum": ["checked", "checked_with_errors", "not_checked"]},
        "notCheckedReason": NULLABLE_STRING,
        "securityNotCheckedReason": NULLABLE_STRING,
        "compileErrorCount": COUNT,
        "compileErrors": {"type": "array", "maxItems": 5, "items": obj({
            "id": {"type": "string", "minLength": 1},
            "count": {"type": "integer", "minimum": 1},
            "example": {"type": "string", "minLength": 1},
        })},
        "findings": {"type": "array", "items": finding},
        "dropped": {"type": "array", "items": dropped},
        "timedOutFiles": STRINGS,
    }),
    "allOf": [
        {
            "if": {"properties": {"status": {"const": "not_checked"}}},
            "then": {"properties": {"notCheckedReason": {"type": "string", "minLength": 1}}},
            "else": {"properties": {"notCheckedReason": {"type": "null"}}},
        },
        # A project not checked at all has no separate security status.
        {
            "if": {"properties": {"status": {"const": "not_checked"}}},
            "then": {"properties": {"securityNotCheckedReason": {"type": "null"}}},
        },
    ],
}

schema = {
    "$schema": "https://json-schema.org/draft/2020-12/schema",
    "$id": "https://modernization-platform/schemas/code-analysis-1.1.0.schema.json",
    "title": "code-analysis 1.1.0",
    **obj({
        "artifactType": {"const": "code-analysis"},
        "artifactVersion": {"const": "1.1.0"},
        "scannerVersion": {"type": "string", "minLength": 1},
        "repositoryId": {"type": "string", "format": "uuid"},
        "repositorySlug": {"type": "string"},
        "passes": obj({"unusedCode": {"type": "boolean"}, "security": {"type": "boolean"}}),
        "limits": obj({"fileSeconds": {"type": "integer", "minimum": 1}, "projectSeconds": {"type": ["integer", "null"], "minimum": 1}}),
        "rules": STRINGS,
        "analyzers": {"type": "array", "items": obj({"name": {"type": "string", "minLength": 1}, "version": {"type": "string", "minLength": 1}})},
        "summary": obj({
            "projectCount": COUNT,
            "checkedCount": COUNT,
            "checkedWithErrorsCount": COUNT,
            "notCheckedCount": COUNT,
            "findingCount": COUNT,
            "securityFindingCount": COUNT,
            "securityNotCheckedCount": COUNT,
            "alreadyReportedCount": COUNT,
            "securityDroppedCount": COUNT,
            "droppedCount": COUNT,
            "timedOutFileCount": COUNT,
        }),
        "projects": {"type": "array", "items": project},
        "warnings": {"type": "array", "items": warning},
    }),
}

(HERE / "code-analysis-1.1.0.schema.json").write_text(json.dumps(schema, indent=2) + "\n", encoding="utf-8", newline="\n")
print("wrote code-analysis-1.1.0.schema.json")
