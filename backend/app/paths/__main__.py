"""Hardcoded path analysis from the command line (docs/38-PATH-CLASSIFICATION.md), without a full rescan: the same
work as the path-classification step, for one repository or every registered one, from their last scan's
fingerprint and their files. The results show on each repository's Projects & fingerprint tab at once.

    python -m app.paths classify --all
    python -m app.paths classify --repository <id>
"""
import argparse
import sys
from pathlib import Path

from app import models


def main(argv: list[str] | None = None) -> int:
    from app.auth import service as auth
    from app.db import SessionLocal
    from app.paths import service

    parser = argparse.ArgumentParser(prog="python -m app.paths", description=__doc__.split("\n\n")[0])
    parser.add_argument("command", choices=("classify",))
    which = parser.add_mutually_exclusive_group(required=True)
    which.add_argument("--all", action="store_true", help="every registered repository")
    which.add_argument("--repository", help="one repository's id")
    args = parser.parse_args(argv)

    db = SessionLocal()
    try:
        auth.cli_actor(db, admin=True)
        query = db.query(models.Repository).filter(models.Repository.deleted_at.is_(None))
        if args.repository:
            query = query.filter(models.Repository.id == args.repository)
        repositories = query.order_by(models.Repository.name).all()
        if not repositories:
            print("no repository found", file=sys.stderr)
            return 1
        failed = 0
        for repository in repositories:
            if not Path(repository.local_path).is_dir():
                print(f"{repository.name}: skipped, its folder {repository.local_path} is not on this machine")
                continue
            try:
                summary = service.classify_repository(db, repository)["summary"]
                db.commit()
            except Exception as exc:  # one repository's problem never stops the others
                db.rollback()
                failed += 1
                print(f"{repository.name}: FAILED: {type(exc).__name__}: {exc}")
                continue
            categories = ", ".join(f"{n} {c}" for c, n in summary["byCategory"].items()) or "none"
            print(f"{repository.name}: {summary['paths']} path(s): {categories}")
        return 1 if failed else 0
    except auth.NotRegistered as refused:
        print(str(refused), file=sys.stderr)
        return 1
    finally:
        db.close()


if __name__ == "__main__":
    sys.exit(main())
