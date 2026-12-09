"""Validation (docs/38-PATH-CLASSIFICATION.md Part E): PASS, FAIL or REVIEW for a classified path, and its
recommendation, by fixed rules over its category and path type. Separate from detection and classification.

1. REVIEW when the category is REVIEW, or PENDING (the LLM has not categorised the path yet): the purpose, and so
   the action, is not known.
2. FAIL for a certificate location that is not resolved at run time: it must meet secure configuration.
3. PASS for a path resolved at run time (ContentRootPath, AppContext.BaseDirectory, Path.GetTempPath,
   Environment.GetFolderPath, %VARIABLE%, Server.MapPath, ~/) or relative to the application.
4. FAIL otherwise: a hardcoded drive, user, network, URI or device location, environment-specific by nature.

A FAIL's recommendation is its category's (path_categories.json); a PASS has the shared PASS recommendation.
"""
from dataclasses import dataclass

from app.paths import types

RESOLVED_AT_RUN_TIME = {"CONTENT_ROOT", "WEB_ROOT", "BASE_DIRECTORY", "SPECIAL_FOLDER", "TEMP_DIRECTORY", "MAP_PATH",
                        "APP_RELATIVE", "ENVIRONMENT_VARIABLE", "RELATIVE"}


@dataclass(frozen=True)
class Verdict:
    status: str
    recommendation: str


def validate(*, category: str, path_type: str) -> Verdict:
    if category in (types.REVIEW, types.PENDING):
        return Verdict("REVIEW", types.recommendation_of(category))
    if category == "CERTIFICATE" and path_type not in RESOLVED_AT_RUN_TIME - {"RELATIVE"}:
        return Verdict("FAIL", types.recommendation_of(category))
    if path_type in RESOLVED_AT_RUN_TIME:
        return Verdict("PASS", types.catalogue()["passRecommendation"])
    return Verdict("FAIL", types.recommendation_of(category))
