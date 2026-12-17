"""A repository's owners (2026-12-18; docs/VDI-SETUP.md, "Owners of a repository").

A repository has a set of owners. Each owner rescans it, saves their own conversion scope and prepares their own
conversions, from their own clone on their own machine. Admins add and remove owners (version-checked, on the Activity
tab). An admin who is not an owner acts as the repository's first owner, as an admin acted as its one owner before.
A repository with no owner is read-only: only an admin can add an owner or delete it; deleting one is refused while it
has any owner.

A removed owner can no longer rescan, change the scope or start a conversion, but their conversions stay theirs: they
open them, run their stages and verify them, from the machine each is on (app.auth.policy).

Discovery results stay shared per repository. A discovery scans the acting owner's clone on their machine: before it
starts, `repositories.local_path` and `registered_host` are pointed at that clone (point_at), so every step, whatever
its language, scans what the owner sees. They then name the checkout the latest discovery scanned.
"""
import datetime
import uuid

from sqlalchemy.orm import Session

from app import models
from app.auth import activity, machine
from app.auth import actor as actors


def rows(db: Session, repository: models.Repository) -> list[models.RepositoryOwner]:
    """The owners, first added first."""
    return (db.query(models.RepositoryOwner).filter(models.RepositoryOwner.repository_id == repository.id)
            .order_by(models.RepositoryOwner.added_at, models.RepositoryOwner.user_id).all())


def ids(db: Session, repository: models.Repository) -> list[uuid.UUID]:
    return [r.user_id for r in rows(db, repository)]


def listing(db: Session, repository: models.Repository, *, preloaded: list[models.RepositoryOwner] | None = None
            ) -> list[dict]:
    """[{user_id, name, login, added_by, added_on, added_at}], first added first. `preloaded`: the repository's rows,
    when a list of repositories loaded every one's at once (by_repository)."""
    out = []
    for r in (rows(db, repository) if preloaded is None else preloaded):
        user = db.get(models.User, r.user_id)
        out.append({"user_id": str(r.user_id), "name": user.name if user else None, "login": user.login if user else None,
                    "added_by": r.added_by, "added_on": r.added_on,
                    "added_at": r.added_at.isoformat(timespec="seconds") if r.added_at else None})
    return out


def by_repository(db: Session, repository_ids: list) -> dict:
    """{repository id: its owner rows, first added first} for many repositories in one query, their users loaded too."""
    out: dict = {rid: [] for rid in repository_ids}
    if not repository_ids:
        return out
    found = (db.query(models.RepositoryOwner).filter(models.RepositoryOwner.repository_id.in_(repository_ids))
             .order_by(models.RepositoryOwner.added_at, models.RepositoryOwner.user_id).all())
    user_ids = {r.user_id for r in found}
    if user_ids:
        db.query(models.User).filter(models.User.id.in_(user_ids)).all()          # into the identity map
    for r in found:
        out[r.repository_id].append(r)
    return out


def refusal_of(listed: list[dict], person: actors.Actor | None) -> str | None:
    """Why this person may not act on a repository with these owners (listing), or None (app.auth.policy)."""
    if person is None:
        return None
    if not listed:
        return "This repository has no owner: it is read-only until an admin adds one. An admin may also delete it."
    if person.is_admin or any(o["user_id"] == str(person.user_id) for o in listed):
        return None
    joined = ", ".join(o["name"] or o["login"] or o["user_id"] for o in listed)
    return f"Only this repository's owners ({joined}) or an admin may do this."


def acting_of(listed: list[dict], person: actors.Actor | None) -> str | None:
    """acting(), from a listing already loaded."""
    if person is None or not listed:
        return None
    if person.user_id is not None and any(o["user_id"] == str(person.user_id) for o in listed):
        return str(person.user_id)
    return listed[0]["user_id"] if person.is_admin else None


def names(db: Session, repository: models.Repository) -> list[str]:
    return [o["name"] or o["login"] or o["user_id"] for o in listing(db, repository)]


def is_owner(db: Session, repository: models.Repository, user_id) -> bool:
    if user_id is None:
        return False
    return db.get(models.RepositoryOwner, (repository.id, uuid.UUID(str(user_id)))) is not None


def first(db: Session, repository: models.Repository) -> uuid.UUID | None:
    found = ids(db, repository)
    return found[0] if found else None


def acting(db: Session, repository: models.Repository, person: actors.Actor | None) -> uuid.UUID | None:
    """The owner a person acts as: themselves when they own it; for an admin who does not, its first owner; else
    None."""
    if person is None or person.user_id is None:
        return first(db, repository) if person is not None and person.is_admin else None
    if is_owner(db, repository, person.user_id):
        return uuid.UUID(str(person.user_id))
    return first(db, repository) if person.is_admin else None


def legacy_owner(repository: models.Repository) -> uuid.UUID | None:
    """The owner of conversions prepared before several owners, whose records name none."""
    return repository.owner_user_id


def owner_of(repository: models.Repository, record: dict | None) -> str | None:
    """A conversion's owner, as a user id string: its record's, else the repository's owner from before."""
    owner = (record or {}).get("owner") or {}
    if owner.get("userId"):
        return owner["userId"]
    legacy = legacy_owner(repository)
    return str(legacy) if legacy else None


def name_of(db: Session, user_id) -> str | None:
    if not user_id:
        return None
    user = db.get(models.User, uuid.UUID(str(user_id)))
    return user.name if user else None


def add_registrant(db: Session, repository: models.Repository) -> None:
    """At registration: the person registering it is its first owner (repositories.owner_user_id says who that is)."""
    if repository.owner_user_id is None or is_owner(db, repository, repository.owner_user_id):
        return
    who = actors.current()
    db.add(models.RepositoryOwner(repository_id=repository.id, user_id=repository.owner_user_id,
                                  added_by="registered it", added_on=who.hostname if who else repository.registered_host,
                                  added_at=datetime.datetime.now(datetime.timezone.utc)))
    db.flush()


class OwnersRefused(ValueError):
    """The owner list is not changed: why, as a sentence."""


def _touch(repository: models.Repository) -> None:
    repository.owners_version = (repository.owners_version or 0) + 1


def add(db: Session, repository: models.Repository, user: models.User) -> bool:
    """Adds `user` as an owner; False when they already are one. The caller has checked the version and commits."""
    if is_owner(db, repository, user.id):
        return False
    if user.deactivated_at is not None:
        raise OwnersRefused(f"{user.name} is not an active user")
    who = actors.current()
    first_one = not ids(db, repository)
    db.add(models.RepositoryOwner(repository_id=repository.id, user_id=user.id, added_by=who.label() if who else None,
                                  added_on=who.hostname if who else None,
                                  added_at=datetime.datetime.now(datetime.timezone.utc)))
    _touch(repository)
    db.flush()
    if first_one:
        # A repository that had no owner keeps the scope saved for it then: its first owner takes it as their own.
        orphan = (db.query(models.ConversionScope).filter(models.ConversionScope.repository_id == repository.id,
                                                          models.ConversionScope.owner_user_id.is_(None)).one_or_none())
        if orphan is not None and not db.query(models.ConversionScope).filter(
                models.ConversionScope.repository_id == repository.id,
                models.ConversionScope.owner_user_id == user.id).first():
            orphan.owner_user_id = user.id
            db.flush()
    activity.record(db, "add repository owner", "repository", str(repository.id),
                    summary=f"{user.name} added as an owner of {repository.name}")
    return True


def remove(db: Session, repository: models.Repository, user: models.User) -> bool:
    """Removes `user` as an owner; False when they are not one. The last owner may be removed: the repository is then
    ownerless and read-only. Their conversions stay theirs. The caller has checked the version and commits."""
    row = db.get(models.RepositoryOwner, (repository.id, user.id))
    if row is None:
        return False
    db.delete(row)
    _touch(repository)
    db.flush()
    left = ids(db, repository)
    activity.record(db, "remove repository owner", "repository", str(repository.id),
                    summary=f"{user.name} removed as an owner of {repository.name}"
                            + ("" if left else "; it has no owner now, and is read-only until an admin adds one"))
    return True


# ---------------------------------------------------------------- the acting owner's checkout

class NoCheckout(ValueError):
    """The acting person has no clone of the repository recorded on this machine: the message says how to record it."""


def checkout_here(db: Session, repository: models.Repository, person: actors.Actor | None,
                  host: str | None = None) -> str:
    """The folder of the acting person's own clone on this machine (app.repositories.clones), or NoCheckout."""
    from app.repositories import clones

    host = host or machine.hostname()
    path = clones.path_for(db, repository, person, host)
    if not path:
        raise NoCheckout(f"You have no clone of {repository.name} recorded on {host}. Record your clone's folder on the "
                         "repository's page (Your clone), then try again: discovery scans your own clone.")
    return path


def point_at(db: Session, repository: models.Repository, path: str, host: str | None = None) -> bool:
    """Points the repository's checkout (`local_path`, `registered_host`) at the folder a discovery is about to scan,
    keeping the folder it named until now as its owner's clone. True when it moved. The caller commits."""
    from app.repositories import clones

    host = host or machine.hostname()
    if repository.local_path == path and repository.registered_host and machine.same(repository.registered_host, host):
        return False
    if repository.registered_host and repository.local_path:
        clones.keep_registered(db, repository)
    repository.local_path = path
    repository.registered_host = host
    db.flush()
    return True


def ready_to_discover(db: Session, repository: models.Repository, person: actors.Actor | None) -> uuid.UUID | None:
    """Before a discovery the person starts (a rescan, Start the next conversion, a scope change with no conversion of
    theirs on this machine): the owner they act as, with the repository's checkout pointed at their own clone here.
    NoCheckout, before anything changes, when they have none recorded here. The caller commits."""
    owner = acting(db, repository, person)
    path = checkout_here(db, repository, person)
    point_at(db, repository, path)
    return owner


def has_conversion_here(repository: models.Repository, owner_user_id) -> bool:
    """Whether the owner has a conversion on this machine (app.engine.convert.owner_records)."""
    from app.engine import convert

    return bool(convert.owner_records(repository, owner_user_id))


def deletion_refusal(db: Session, repository: models.Repository) -> str | None:
    """Why the repository may not be deleted (soft or hard): it still has owners. An admin removes them first."""
    found = names(db, repository)
    if found:
        return (f"Not deleted: {repository.name} still has {'an owner' if len(found) == 1 else 'owners'} "
                f"({', '.join(found)}). An admin removes every owner first; a repository with no owner can be deleted.")
    return None
