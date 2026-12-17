#!/usr/bin/env python3
"""List the dependencies in pyproject.toml that are missing or older than the minimum.

Used by install.sh and install.ps1. Prints one requirement per line (for example
``filelock>=4.3.0``) for every dependency that is not installed or is older than
its minimum, in the Python that runs this script.

``--python`` prints which Python is running this script, and nothing else.

Exit status: 0 = checked (the list may be empty), 3 = a requirement line could
not be read, 4 = pyproject.toml itself could not be read (missing, unreadable,
not valid TOML, or with no ``[project] dependencies``). The installers stop on
either instead of skipping the problem.

Only ``name`` and ``name>=version`` are understood on purpose. Anything else
(``<``, ``~=``, ``==``, extras, markers) stops the installer, so a requirement
is never silently left unchecked.

Versions follow PEP 440 ordering: ``4.3.0.dev1 < 4.3.0rc1 < 4.3.0 < 4.3.0.post1``,
``4.3`` equals ``4.3.0``. A version that cannot be read counts as too old.
"""
from __future__ import annotations

import importlib.metadata as md
import re
import sys
from typing import Any

_VERSION = re.compile(
    r"""^\s*v?
    (?:(?P<epoch>[0-9]+)!)?
    (?P<release>[0-9]+(?:\.[0-9]+)*)
    (?P<pre>[-_.]?(?P<pre_l>alpha|a|beta|b|preview|pre|c|rc)[-_.]?(?P<pre_n>[0-9]+)?)?
    (?P<post>(?:-(?P<post_n1>[0-9]+))|(?:[-_.]?(?P<post_l>post|rev|r)[-_.]?(?P<post_n2>[0-9]+)?))?
    (?P<dev>[-_.]?dev[-_.]?(?P<dev_n>[0-9]+)?)?
    (?:\+[a-z0-9]+(?:[-_.][a-z0-9]+)*)?
    \s*$""",
    re.VERBOSE | re.IGNORECASE,
)
_REQUIREMENT = re.compile(
    r"^(?P<name>[A-Za-z0-9][A-Za-z0-9_.\-]*)\s*(?:>=\s*(?P<minimum>[^\s,;<>=!~]+))?$"
)
_INF = float("inf")


def version_key(text: str) -> tuple[Any, ...] | None:
    """A sort key for a PEP 440 version, or None if ``text`` is not one."""
    m = _VERSION.match(text)
    if not m:
        return None
    release = [int(x) for x in m.group("release").split(".")]
    while len(release) > 1 and release[-1] == 0:
        release.pop()
    pre: tuple[float, int] | tuple[()] = ()
    if m.group("pre_l"):
        letter = m.group("pre_l").lower()
        rank = {"a": 0, "alpha": 0, "b": 1, "beta": 1}.get(letter, 2)
        pre = (rank, int(m.group("pre_n") or 0))
    post = None
    if m.group("post"):
        post = int(m.group("post_n1") or m.group("post_n2") or 0)
    dev = int(m.group("dev_n") or 0) if m.group("dev") else None
    # Same ordering rules as packaging.version: a bare dev release sorts before
    # every pre-release of the same number; no pre-release sorts after all of them.
    if not pre and post is None and dev is not None:
        pre_key: tuple[float, float] = (-_INF, 0)
    elif not pre:
        pre_key = (_INF, 0)
    else:
        pre_key = pre  # type: ignore[assignment]
    post_key = -_INF if post is None else post
    dev_key = _INF if dev is None else dev
    return (int(m.group("epoch") or 0), tuple(release), pre_key, post_key, dev_key)


class UnreadablePyproject(Exception):
    """pyproject.toml itself could not be read as a dependency list.

    Distinct from ``ValueError`` (one bad dependency line, which the
    installer could in principle point at): this is the whole file missing,
    unreadable, not valid TOML, or with no ``[project] dependencies``.
    """


def read_requirements(pyproject: str) -> list[tuple[str, str, str | None]]:
    """(line, name, minimum) for each dependency.

    Raises ``UnreadablePyproject`` if the file itself cannot be read as a
    dependency list, or ``ValueError`` on one dependency line it cannot read.
    """
    import tomllib  # Python 3.11+; imported here so `--python` still works on an older one

    try:
        with open(pyproject, "rb") as f:
            data = tomllib.load(f)
    except OSError as exc:
        raise UnreadablePyproject(f"{pyproject}: {exc.strerror or exc}") from exc
    except tomllib.TOMLDecodeError as exc:
        raise UnreadablePyproject(f"{pyproject} is not valid TOML: {exc}") from exc
    try:
        deps = data["project"]["dependencies"]
    except (KeyError, TypeError) as exc:
        raise UnreadablePyproject(
            f"{pyproject} has no readable [project] dependencies list") from exc
    out = []
    for dep in deps:
        m = _REQUIREMENT.match(dep.strip())
        minimum = m.group("minimum") if m else None
        if not m or (minimum is not None and version_key(minimum) is None):
            raise ValueError(dep)
        out.append((dep.strip(), m.group("name"), minimum))
    return out


def stale(requirements: list[tuple[str, str, str | None]]) -> list[str]:
    out = []
    for line, name, minimum in requirements:
        try:
            have = md.version(name)
        except md.PackageNotFoundError:
            out.append(line)
            continue
        if minimum is None:
            continue
        have_key, need_key = version_key(have), version_key(minimum)
        if have_key is None or have_key < need_key:  # type: ignore[operator]
            out.append(line)
    return out


def main(argv: list[str]) -> int:
    if argv[1:] == ["--python"]:
        print(f"{sys.executable} ({sys.version.split()[0]})")
        return 0
    if len(argv) != 2:
        print("usage: check_requirements.py <pyproject.toml>", file=sys.stderr)
        return 2
    try:
        requirements = read_requirements(argv[1])
    except UnreadablePyproject as exc:
        print(f"Cannot read {exc}. Fix the file, or re-run with the right PYTHON "
              f"and working directory.", file=sys.stderr)
        return 4
    except ValueError as exc:
        print(f"Cannot read the requirement line {str(exc)!r} in {argv[1]}. "
              f"Only 'name' and 'name>=version' are understood; fix the line or the installer.",
              file=sys.stderr)
        return 3
    for line in stale(requirements):
        print(line)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
