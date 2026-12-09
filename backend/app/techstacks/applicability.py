"""Which items apply to which tech stack's projects (docs/DATA-MODEL-MULTI-TECH-STACK.html, section 4).

An item with no binding has the one detection it always had, on `catalog_items`, and applies to .NET projects: nothing
changes for any item that exists today. An item that has bindings, and none for .NET, was written for another stack
(a React item): it does not apply to a .NET project, and detection skips it by the same path `excluded_roles` takes
(counted as excluded, no occurrence row), so it is never reported as `checked_absent` on code it cannot have.
"""
from sqlalchemy.orm import Session

from app import models

DOTNET = "dotnet"


def items_not_for_dotnet(db: Session) -> set[str]:
    """The ids of the items that have a live binding and none for .NET."""
    stacks_by_item: dict[str, set[str]] = {}
    for item_id, tech_stack_id in db.query(
            models.ItemTechStackBinding.item_id, models.ItemTechStackBinding.tech_stack_id).filter(
            models.ItemTechStackBinding.deleted_at.is_(None)):
        stacks_by_item.setdefault(item_id, set()).add(tech_stack_id)
    return {item_id for item_id, stacks in stacks_by_item.items() if DOTNET not in stacks}


# ---------- evaluating a project of another tech stack ----------

# Role derivation is a per tech stack function (docs/DATA-MODEL-MULTI-TECH-STACK.html, section 5). The npm stack has one
# role for now: its excluded_roles are read against it. A finer derivation (a test or tooling package) comes with the
# React screens.
STACK_ROLE = "APPLICATION"

# The capability a project's fingerprint records for each extractor that can be missing on a machine (the analyzer needs
# Node and the typescript package). When the capability is absent the extractor's signals were not looked for.
EXTRACTOR_CAPABILITY = {"ReactCodeExtractor": "typescriptCompilerApi"}
NEVER_SEEN = "999999.0.0"


def stack_project_metadata(project, fingerprint) -> dict:
    """The metadata fields a binding's `metadata` conditions can read for a project that is not MSBuild: what its
    discovery recorded. Fields with no meaning for the stack are None, so a condition on one is `not_checked`."""
    return {
        "windowsOnlyAssemblies": None, "classicWebProject": None, "outputType": None, "projectSdk": None,
        "projectFormat": project.project_format,
        "packageManagement": project.package_management_style,
        "frameworkFamily": project.framework_family,
        "frameworkVersion": project.framework_version,
        "structuralType": project.structural_type,
        "extension": project.extension,
        "fingerprintStatus": (fingerprint.fingerprint_status.upper() if fingerprint else "SKIPPED"),
    }


def unchecked_signals(fingerprint, extractor_of_signal: dict[str, str]) -> dict[str, str]:
    """{signal: a version no scan has} for the signals whose extractor could not run when this project was fingerprinted,
    which the detection reads as `not_checked`."""
    capabilities = (fingerprint.analysis_capabilities if fingerprint else None) or {}
    return {signal: NEVER_SEEN for signal, extractor in extractor_of_signal.items()
            if extractor in EXTRACTOR_CAPABILITY and not capabilities.get(EXTRACTOR_CAPABILITY[extractor])}
