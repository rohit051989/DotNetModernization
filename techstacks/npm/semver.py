"""The small part of semantic versioning the dependency assessment needs: read a version, and say how far one is from another.

Not a full semver or range implementation, and it says so: a declared range (`^17.0.2`, `~4.1`, `>=3 <5`) is reduced to
the lowest version it names, which is what the project is written for when no lock file says what is installed.
"""
import re

_VERSION = re.compile(r"(\d+)(?:\.(\d+))?(?:\.(\d+))?(?:-([0-9A-Za-z.-]+))?")


def parse(text: str | None) -> tuple[int, int, int, str | None] | None:
    """(major, minor, patch, prerelease) from `1.2.3`, `v1.2`, `^1.2.3`, `~1`, `>=1.2.3 <2`, or None for anything else
    (`latest`, a URL, a git ref, a workspace link)."""
    if not text:
        return None
    first = re.sub(r"^[\s=v^~<>]+", "", text.strip().split("||")[0].strip())
    match = _VERSION.match(first)
    if not match or not first[:1].isdigit():
        return None
    major, minor, patch, pre = match.groups()
    return int(major), int(minor or 0), int(patch or 0), pre


def _prerelease_key(pre: str) -> tuple:
    # semver 11.4: dot-separated identifiers, numeric ones compared as numbers and sorting before text ones, so
    # rc.9 < rc.10 and 1.0.0-1 < 1.0.0-alpha; a longer list sorts after its own prefix.
    return tuple((0, int(part), "") if part.isdigit() else (1, 0, part) for part in pre.split("."))


def _key(parsed):
    # A release sorts after its own prereleases.
    return parsed[:3], (1, ()) if parsed[3] is None else (0, _prerelease_key(parsed[3]))


def distance(current: str | None, latest: str | None) -> str | None:
    """How far `current` is behind `latest`: "same", "ahead", "patch", "minor" or "major". None when either is not a
    version. A prerelease of the latest release counts as behind it."""
    a, b = parse(current), parse(latest)
    if a is None or b is None:
        return None
    if _key(a) == _key(b):
        return "same"
    if _key(a) > _key(b):
        return "ahead"
    if a[0] != b[0]:
        return "major"
    if a[1] != b[1]:
        return "minor"
    return "patch"
