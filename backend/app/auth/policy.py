"""Who may take each action, enforced in the backend for every API call (app.auth.http), never only in the UI.

Two roles:
- admin: everything, including the catalog, users, engagements, decisions and confirmations;
- developer: registers repositories, and acts on the ones they own.

A repository has a set of owners (app.repositories.owners; the developer who registers it is the first). An owner may
rescan it, edit it, save their own conversion scope, start their own next conversion, and resume or stop its jobs; an
admin who is not an owner acts as its first owner. A conversion is its owner's: they (or an admin) open it, run its
stages, verify it and remove it when superseded and never run, from the machine its files are on, even after they
stop being an owner. Admins add and remove owners. A repository with no owner is read-only: only an admin may add an
owner or delete it, and deleting a repository is refused while it has any owner (restoring a soft-deleted one is an
admin's, CLAUDE.md rule 7). Everyone else sees it read-only.

Reading is open to everyone signed in. Every change not listed below is for admins only, so a new route is safe by
default: it must be listed here to be open to developers.
"""
import uuid

from sqlalchemy.orm import Session

from app import models
from app.auth import actor as actors

ANY, OWNER, EXECUTION_OWNER, CONVERSION_OWNER = "any", "owner", "execution_owner", "conversion_owner"

# (method, route path) -> rule, for changes open beyond admins.
RULES: dict[tuple[str, str], str] = {
    # The person's own session and password.
    ("POST", "/api/auth/sign-out"): ANY,
    ("POST", "/api/auth/password"): ANY,
    # Read-only checks and the person's own editor.
    ("POST", "/api/engagements/{engagement_id}/repositories/inspect-path"): ANY,
    ("POST", "/api/engagements/{engagement_id}/repositories/inspect-url"): ANY,
    ("POST", "/api/workflow/jobs/validate"): ANY,
    ("POST", "/api/workflow/step-policies/validate"): ANY,
    ("POST", "/api/engagements/{engagement_id}/step-policies/validate"): ANY,
    ("POST", "/api/editors/visual-studio/open"): ANY,
    # The Artifactory repositories an engagement's scans ask (the Artifactory tab): shared by the engagement, so anyone signed in may
    # list one or take it off. They hold no credential.
    ("POST", "/api/engagements/{engagement_id}/artifactories"): ANY,
    ("DELETE", "/api/engagements/{engagement_id}/artifactories/{artifactory_id}"): ANY,
    # Test connection: asks an artifactory with the caller's own machine's login, on their own backend; changes nothing.
    # (Editing a saved one, PUT /api/engagements/{engagement_id}/artifactories/{artifactory_id}, is admins only: not
    # listed.)
    ("POST", "/api/engagements/{engagement_id}/artifactory/test-connection"): ANY,
    # Registering a repository: anyone signed in, who then owns it. The hosting OS pair (current_hosting_os,
    # target_hosting_os) is a field rule on this route and on PUT /api/repositories/{id}: only an admin may set a
    # value other than the default or the stored one (app.routers.repositories._require_admin_to_set_hosting).
    ("POST", "/api/engagements/{engagement_id}/repositories/register"): ANY,
    # Each person's own clone of a repository, on their own machine: theirs to record or forget, whoever owns it.
    ("POST", "/api/repositories/{repository_id}/clone"): ANY,
    ("DELETE", "/api/repositories/{repository_id}/clone"): ANY,
    # An owner's repository. Deleting one (DELETE, and the hard deletion) is an admin's, and only once it has no owner:
    # not listed here.
    ("PUT", "/api/repositories/{repository_id}"): OWNER,
    ("POST", "/api/repositories/{repository_id}/rescan"): OWNER,
    ("POST", "/api/repositories/{repository_id}/verify-path"): OWNER,
    ("POST", "/api/repositories/{repository_id}/conversions"): OWNER,
    # A conversion is its owner's, on the machine its files are on (CONVERSION_OWNER).
    ("POST", "/api/repositories/{repository_id}/conversions/{number}/verify"): CONVERSION_OWNER,
    # A superseded conversion nobody ran: its worktree and branch, on its machine (app.engine.convert.remove_superseded).
    ("POST", "/api/repositories/{repository_id}/conversions/{number}/removal"): CONVERSION_OWNER,
    # Builds and tests its npm projects, on its machine.
    ("POST", "/api/repositories/{repository_id}/baseline-verification"): OWNER,
    # The stages before the conversion (app.engine.stages): Check result reads the evidence in its worktree; a skip,
    # with a reason, is the owner's.
    ("POST", "/api/repositories/{repository_id}/conversions/{number}/stages/check"): CONVERSION_OWNER,
    ("POST", "/api/repositories/{repository_id}/conversions/{number}/stages/{stage}/skip"): CONVERSION_OWNER,
    # Redact and keep: an external preparation output refused for its secrets, redacted in its worktree and kept.
    ("POST", "/api/repositories/{repository_id}/conversions/{number}/stages/external/redact"): CONVERSION_OWNER,
    # An installation-specific extension's post-check (app.extensions): reads its worktree and records the result.
    ("POST", "/api/repositories/{repository_id}/conversions/{number}/extensions/{extension_id}/check"): CONVERSION_OWNER,
    # Which of its projects the owner's conversions cover: saving a changed one prepares their next conversion, from
    # their own clone on their own machine (the route checks it is recorded).
    ("PUT", "/api/repositories/{repository_id}/scope"): OWNER,
    # The LLM category mapping (38-PATH-CLASSIFICATION.md Part F): reading the agent's answers file, and preparing the
    # pack again, both in the repository's run output.
    ("POST", "/api/repositories/{repository_id}/hardcoded-paths/llm/sync"): OWNER,
    ("POST", "/api/repositories/{repository_id}/hardcoded-paths/llm/prepare"): OWNER,
    ("POST", "/api/repositories/{repository_id}/hardcoded-paths/llm/open-vscode"): OWNER,
    # A job on the owner's repository.
    ("POST", "/api/workflow/executions/{execution_id}/resume"): EXECUTION_OWNER,
    ("POST", "/api/workflow/executions/{execution_id}/stop"): EXECUTION_OWNER,
}

READ_METHODS = ("GET", "HEAD", "OPTIONS")

# Actions on the checkout the latest discovery scanned and its run output, which exist only on that machine. A rescan,
# a scope save and Start the next conversion are not here: they act on the person's own clone on their own machine,
# which the routes check is recorded (app.repositories.owners.checkout_here). A conversion's actions are checked against
# the machine its files are on (CONVERSION_OWNER).
ON_ITS_MACHINE = {
    ("POST", "/api/repositories/{repository_id}/verify-path"),
    ("POST", "/api/repositories/{repository_id}/baseline-verification"),
    ("POST", "/api/repositories/{repository_id}/hardcoded-paths/llm/sync"),
    ("POST", "/api/repositories/{repository_id}/hardcoded-paths/llm/prepare"),
    ("POST", "/api/repositories/{repository_id}/hardcoded-paths/llm/open-vscode"),
}


def owner_name(db: Session, repository: models.Repository) -> str | None:
    """The owners' names, joined (app.repositories.owners); None when it has none."""
    from app.repositories import owners

    found = owners.names(db, repository)
    return ", ".join(found) if found else None


def repository_refusal(db: Session, actor: actors.Actor, repository: models.Repository) -> str | None:
    """Why this person may not act on this repository, or None."""
    from app.repositories import owners

    return owners.refusal_of(owners.listing(db, repository), actor)


def conversion_refusal(db: Session, actor: actors.Actor, repository: models.Repository, number) -> str | None:
    """Why this person may not act on conversion `number`, or None: it is its owner's (or an admin's), on the machine
    its files are on, whether or not that owner still owns the repository."""
    from app.auth import machine
    from app.engine import numbers
    from app.repositories import owners

    try:
        row = numbers.row(db, repository.id, int(number))
    except (TypeError, ValueError):
        return None                       # the route answers 404/422 itself
    owner = str(row.owner_user_id) if row is not None and row.owner_user_id else owners.owner_of(repository, None)
    host = row.hostname if row is not None else repository.registered_host
    if host and actor.hostname and not machine.same(host, actor.hostname):
        return (f"Conversion {number}'s files are on {host}: act on it from the platform there.")
    if actor.is_admin or (owner is not None and str(actor.user_id) == owner):
        return None
    name = owners.name_of(db, owner) if owner else None
    return f"Conversion {number} is {name + chr(39) + 's' if name else 'its owner' + chr(39) + 's'}: only they or an admin may act on it."


def machine_refusal(repository: models.Repository, host: str | None) -> str | None:
    """Why an action on the repository's folder cannot be taken from this machine, or None."""
    from app.auth import machine

    if repository.registered_host and host and not machine.same(repository.registered_host, host):
        return (f"This repository was registered on {repository.registered_host}: its folder and run output are on that "
                "machine, so do this from the platform there.")
    return None


def _execution_repository(db: Session, execution_id: str) -> models.Repository | None:
    try:
        execution = db.get(models.WfJobExecution, uuid.UUID(str(execution_id)))
    except ValueError:
        return None
    if execution is None:
        return None
    instance = db.get(models.WfJobInstance, execution.job_instance_id)
    repository_id = (instance.parameters or {}).get("repository_id") if instance else None
    if not repository_id:
        return None
    try:
        return db.get(models.Repository, uuid.UUID(str(repository_id)))
    except ValueError:
        return None


def refusal(db: Session, actor: actors.Actor, method: str, route_path: str, path_params: dict) -> str | None:
    """Why this person may not make this call, or None."""
    if method in READ_METHODS:
        return None
    rule = RULES.get((method, route_path))
    if rule == OWNER:
        try:
            repository = db.get(models.Repository, uuid.UUID(str(path_params.get("repository_id"))))
        except ValueError:
            return None                       # the route answers 404/422 itself
        if repository is None:
            return None
        if (method, route_path) in ON_ITS_MACHINE and (why := machine_refusal(repository, actor.hostname)):
            return why
        return repository_refusal(db, actor, repository)
    if rule == CONVERSION_OWNER:
        try:
            repository = db.get(models.Repository, uuid.UUID(str(path_params.get("repository_id"))))
        except ValueError:
            return None
        if repository is None:
            return None
        return conversion_refusal(db, actor, repository, path_params.get("number"))
    if actor.is_admin or rule == ANY:
        return None
    if rule == EXECUTION_OWNER:
        repository = _execution_repository(db, path_params.get("execution_id"))
        if repository is None:
            return "Only an admin may act on a job that is not about one repository."
        return repository_refusal(db, actor, repository)
    return "Only an admin may do this: a developer registers repositories and acts on the ones they own."
