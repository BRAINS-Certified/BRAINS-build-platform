"""scripts/check_requirements.py: the version check both installers share."""
import importlib.util
import itertools
import sys
from pathlib import Path

import pytest
from packaging.version import Version

REPO = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("check_requirements",
                                              REPO / "scripts" / "check_requirements.py")
cr = importlib.util.module_from_spec(spec)
sys.modules["check_requirements"] = cr
spec.loader.exec_module(cr)

VERSIONS = [
    "4.3.0.dev1", "4.3.0a1", "4.3.0a2", "4.3.0b1", "4.3.0rc1", "4.3.0rc2", "4.3.0",
    "4.3", "4.3.0.post1", "4.3.1.dev0", "4.3.1", "4.10.0", "4.2.9", "3.32.0", "4.6.1",
    "1!0.1", "4.3.0+local", "4.3.0-1", "4.3.0.RC1", "v4.3.0", "4.3.0alpha1", "4.3.0c1",
    "10.0", "2.6", "2.13.4", "0.18", "0.19.1",
]


@pytest.mark.parametrize("a,b", list(itertools.product(VERSIONS, VERSIONS)))
def test_ordering_matches_the_pep_440_reference(a, b):
    ka, kb = cr.version_key(a), cr.version_key(b)
    va, vb = Version(a), Version(b)
    # Local labels are ignored on purpose (4.3.0+local counts as 4.3.0).
    va = Version(va.public)
    vb = Version(vb.public)
    assert (ka < kb) == (va < vb)
    assert (ka == kb) == (va == vb)


@pytest.mark.parametrize("text", ["", "abc", "4.3.0.x", "4..3", "4.3.0 beta"])
def test_unreadable_versions_are_none(text):
    assert cr.version_key(text) is None


def _write(tmp: Path, deps: list[str]) -> Path:
    path = tmp / "pyproject.toml"
    items = ", ".join('"' + d + '"' for d in deps)
    path.write_text(f'[project]\nname = "x"\nversion = "1"\ndependencies = [{items}]\n')
    return path


def _dist(root: Path, name: str, version: str) -> None:
    d = root / f"{name}-{version}.dist-info"
    d.mkdir(parents=True)
    (d / "METADATA").write_text(f"Metadata-Version: 2.1\nName: {name}\nVersion: {version}\n")


@pytest.fixture
def fake_site(tmp_path, monkeypatch):
    site = tmp_path / "site"
    site.mkdir()
    monkeypatch.syspath_prepend(str(site))
    return site


@pytest.mark.parametrize("have,is_stale", [
    ("4.2.9", True), ("4.3.0.dev1", True), ("4.3.0a1", True), ("4.3.0rc1", True),
    ("4.3.0", False), ("4.3", False), ("4.3.0.post1", False), ("4.10.0", False),
    ("5.0", False), ("3.32.0", True),
])
def test_installed_version_against_the_minimum(tmp_path, fake_site, have, is_stale):
    _dist(fake_site, "zzfakepkg", have)
    reqs = cr.read_requirements(str(_write(tmp_path, ["zzfakepkg>=4.3.0"])))
    assert cr.stale(reqs) == (["zzfakepkg>=4.3.0"] if is_stale else [])


def test_a_missing_package_is_stale(tmp_path):
    reqs = cr.read_requirements(str(_write(tmp_path, ["zz-not-installed-anywhere>=1.0"])))
    assert cr.stale(reqs) == ["zz-not-installed-anywhere>=1.0"]


def test_an_unreadable_installed_version_counts_as_too_old(tmp_path, fake_site):
    _dist(fake_site, "zzfakepkg", "banana")
    reqs = cr.read_requirements(str(_write(tmp_path, ["zzfakepkg>=1.0"])))
    assert cr.stale(reqs) == ["zzfakepkg>=1.0"]


@pytest.mark.parametrize("line", [
    "filelock>=4.3.0,<5", "filelock==4.3.0", "filelock~=4.3", "filelock>4.3",
    "filelock[extra]>=4.3", "filelock>=4.3; python_version>'3.8'", "filelock>=", ">=4.3",
    "filelock>=banana", "filelock @ https://example.invalid/x.whl",
])
def test_a_line_it_cannot_read_stops_the_check(tmp_path, capsys, line):
    path = _write(tmp_path, ["click>=8.1", line])
    assert cr.main(["x", str(path)]) == 3
    assert line in capsys.readouterr().err


def test_a_plain_name_needs_only_to_be_installed(tmp_path, fake_site):
    _dist(fake_site, "zzfakepkg", "0.0.1")
    reqs = cr.read_requirements(str(_write(tmp_path, ["zzfakepkg"])))
    assert cr.stale(reqs) == []


def test_the_repo_pyproject_is_readable_and_met():
    assert cr.main(["x", str(REPO / "pyproject.toml")]) == 0


# ------------------------------------------------- R7: the file itself unreadable

def test_a_missing_pyproject_gives_a_clear_message_not_a_line_message(tmp_path, capsys):
    missing = tmp_path / "pyproject.toml"
    assert cr.main(["x", str(missing)]) == 4
    err = capsys.readouterr().err
    assert str(missing) in err
    assert "requirement line" not in err  # that message is for one bad line, not the whole file


def test_an_unreadable_pyproject_gives_a_clear_message(tmp_path, capsys):
    path = _write(tmp_path, ["click>=8.1"])
    path.chmod(0o000)
    try:
        assert cr.main(["x", str(path)]) == 4
    finally:
        path.chmod(0o644)
    assert str(path) in capsys.readouterr().err


def test_a_malformed_toml_file_gives_a_clear_message(tmp_path, capsys):
    path = tmp_path / "pyproject.toml"
    path.write_text("this is not = [valid toml\n")
    assert cr.main(["x", str(path)]) == 4
    assert str(path) in capsys.readouterr().err


def test_a_pyproject_with_no_dependencies_list_gives_a_clear_message(tmp_path, capsys):
    path = tmp_path / "pyproject.toml"
    path.write_text('[tool.other]\nx = 1\n')
    assert cr.main(["x", str(path)]) == 4
    assert str(path) in capsys.readouterr().err
