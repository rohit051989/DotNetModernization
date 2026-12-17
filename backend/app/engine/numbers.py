"""Conversion numbers (2026-12-18): unique across a repository's owners and machines, allocated from the database.

Each conversion's number, owner and machine is a `repository_conversions` row. A new number is the highest one known
plus one: the highest row, the highest any machine published (app.results.conversions) and the highest record on this
machine, so conversions prepared before rows existed are never numbered again. It is taken under a lock on the
repository's row and committed at once, in its own transaction, so two owners preparing at once get different numbers.
"""
import uuid

from sqlalchemy import func
from sqlalchemy.orm import Session

from app import models


def _published_max(db: Session, repository_id) -> int:
    best = 0
    for row in db.query(models.ConversionResult).filter(models.ConversionResult.repository_id == repository_id):
        for entry in (row.conversions or {}).get("entries") or []:
            if isinstance(entry.get("number"), int):
                best = max(best, entry["number"])
    return best


def highest(db: Session, repository_id, local: int = 0) -> int:
    rows = (db.query(func.max(models.RepositoryConversion.number))
            .filter(models.RepositoryConversion.repository_id == repository_id).scalar()) or 0
    return max(rows, _published_max(db, repository_id), local)


def next_number(db: Session, repository_id, local: int = 0) -> int:
    """The number the next conversion would get (shown on the Conversion tab; not reserved)."""
    return highest(db, repository_id, local) + 1


def allocate(db: Session, repository_id, owner_user_id, host: str, local: int = 0) -> int:
    """Reserves the next number for a conversion of `owner_user_id` on `host`, committed in its own transaction."""
    with Session(bind=db.get_bind()) as own:
        own.query(models.Repository).filter(models.Repository.id == repository_id).with_for_update().one()
        number = highest(own, repository_id, local) + 1
        own.add(models.RepositoryConversion(repository_id=repository_id, number=number,
                                            owner_user_id=uuid.UUID(str(owner_user_id)) if owner_user_id else None,
                                            hostname=host))
        own.commit()
    return number


def release(db: Session, repository_id, number: int) -> None:
    """A number whose creation failed (convert._undo_creation): free again, so the next preparation takes it."""
    with Session(bind=db.get_bind()) as own:
        own.query(models.RepositoryConversion).filter_by(repository_id=repository_id, number=number).delete()
        own.commit()


def row(db: Session, repository_id, number: int) -> models.RepositoryConversion | None:
    return db.get(models.RepositoryConversion, (uuid.UUID(str(repository_id)), int(number)))


def register(db: Session, repository: models.Repository, records: list[dict], host: str) -> None:
    """Conversions on this machine with no row yet (prepared before rows existed): each gets one, with the owner its
    record names, else the repository's owner from before. Flushes; the caller commits."""
    from app.repositories import owners

    known = {n for (n,) in db.query(models.RepositoryConversion.number)
             .filter(models.RepositoryConversion.repository_id == repository.id)}
    for rec in records:
        if rec["number"] in known:
            continue
        owner = owners.owner_of(repository, rec)
        db.add(models.RepositoryConversion(repository_id=repository.id, number=rec["number"],
                                           owner_user_id=uuid.UUID(owner) if owner else None,
                                           hostname=(rec.get("machine") or host)))
    db.flush()
