"""install.sh must check dependency versions against pyproject.toml, not only imports.

Everything runs with HOME, CLAUDE_HOME and the launcher folder pointed into a
temporary folder, and pip is switched off (BBP_NO_PIP=1), so the real machine
and its tools are never touched.
"""
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]
pytestmark = pytest.mark.skipif(shutil.which("bash") is None, reason="needs bash")


def _install(tmp: Path, extra_path: Path | None = None) -> subprocess.CompletedProcess:
    (tmp / "bin").mkdir(exist_ok=True)
    env = {
        "HOME": str(tmp / "home"),
        "CLAUDE_HOME": str(tmp / "home" / ".claude"),
        "BBP_BIN_DIR": str(tmp / "bin"),
        "PYTHON": sys.executable,
        "BBP_NO_PIP": "1",
        # tmp/bin first so `command -v bbp` finds the throwaway launcher and the
        # script never tries to link into /usr/local/bin.
        "PATH": f"{tmp / 'bin'}{os.pathsep}/usr/bin{os.pathsep}/bin",
    }
    if extra_path is not None:
        env["PYTHONPATH"] = str(extra_path)
    return subprocess.run(["bash", str(REPO / "install.sh")], env=env, capture_output=True,
                          text=True, timeout=120)


def test_current_dependencies_install(tmp_path: Path):
    r = _install(tmp_path)
    assert r.returncode == 0, r.stderr
    assert (tmp_path / "bin" / "bbp").exists()


def test_old_filelock_is_refused_and_nothing_is_installed(tmp_path: Path):
    fake = tmp_path / "old"
    dist = fake / "filelock-3.32.0.dist-info"
    dist.mkdir(parents=True)
    (dist / "METADATA").write_text("Metadata-Version: 2.1\nName: filelock\nVersion: 3.32.0\n")
    r = _install(tmp_path, extra_path=fake)
    assert r.returncode == 1
    assert "filelock>=" in r.stdout
    assert "pip" in r.stderr
    assert not (tmp_path / "home" / ".claude" / "skills").exists()
    assert not (tmp_path / "bin" / "bbp").exists()


# --------------------------------------------------------------- rework 1 (T5)

def _fake_python(tmp: Path, log: Path, pip_exit: int = 0) -> Path:
    """A python that records `-m pip ...` calls instead of running pip."""
    script = tmp / "fakepython"
    script.write_text(
        "#!/bin/sh\n"
        'if [ "$1" = "-m" ] && [ "$2" = "pip" ]; then\n'
        f'  echo "$@" >> "{log}"\n'
        f"  exit {pip_exit}\n"
        "fi\n"
        f'exec "{sys.executable}" "$@"\n'
    )
    script.chmod(0o755)
    return script


def _old_filelock(tmp: Path, version: str = "3.32.0") -> Path:
    fake = tmp / "old"
    dist = fake / f"filelock-{version}.dist-info"
    dist.mkdir(parents=True)
    (dist / "METADATA").write_text(f"Metadata-Version: 2.1\nName: filelock\nVersion: {version}\n")
    return fake


def _run(tmp: Path, python: Path | str, repo: Path = REPO, **extra) -> subprocess.CompletedProcess:
    (tmp / "bin").mkdir(exist_ok=True)
    env = {
        "HOME": str(tmp / "home"), "CLAUDE_HOME": str(tmp / "home" / ".claude"),
        "BBP_BIN_DIR": str(tmp / "bin"), "PYTHON": str(python),
        "PATH": f"{tmp / 'bin'}{os.pathsep}/usr/bin{os.pathsep}/bin",
        **extra,
    }
    return subprocess.run(["bash", str(repo / "install.sh")], env=env, capture_output=True,
                          text=True, timeout=120)


def test_pip_is_run_with_the_reviewed_constraints(tmp_path: Path):
    log = tmp_path / "pip.log"
    r = _run(tmp_path, _fake_python(tmp_path, log),
             PYTHONPATH=str(_old_filelock(tmp_path)))
    called = log.read_text()
    assert "-m pip install --upgrade -c " in called
    assert str(REPO / "requirements.txt") in called
    assert "filelock>=4.3.0" in called
    # the fake pip changed nothing, so the installer must notice and stop
    assert r.returncode == 1
    assert "still not met" in r.stderr
    assert not (tmp_path / "bin" / "bbp").exists()


def test_a_failing_pip_stops_the_install(tmp_path: Path):
    log = tmp_path / "pip.log"
    r = _run(tmp_path, _fake_python(tmp_path, log, pip_exit=1),
             PYTHONPATH=str(_old_filelock(tmp_path)))
    assert r.returncode == 1
    assert "pip could not install them" in r.stderr
    assert not (tmp_path / "home" / ".claude" / "skills").exists()


def test_no_pip_means_pip_is_never_called(tmp_path: Path):
    log = tmp_path / "pip.log"
    r = _run(tmp_path, _fake_python(tmp_path, log), BBP_NO_PIP="1",
             PYTHONPATH=str(_old_filelock(tmp_path)))
    assert r.returncode == 1
    assert not log.exists()
    assert "nothing was installed" in r.stderr
    assert "-c " + str(REPO / "requirements.txt") in r.stderr


@pytest.mark.parametrize("version", ["4.3.0.dev1", "4.3.0a1", "4.3.0rc1", "4.2.9"])
def test_pre_release_and_dev_builds_below_the_minimum_are_replaced(tmp_path: Path, version):
    r = _run(tmp_path, sys.executable, BBP_NO_PIP="1",
             PYTHONPATH=str(_old_filelock(tmp_path, version)))
    assert r.returncode == 1
    assert "filelock>=4.3.0" in r.stdout


@pytest.mark.parametrize("version", ["4.3.0", "4.3", "4.3.0.post1", "4.6.1"])
def test_a_version_at_or_above_the_minimum_is_kept(tmp_path: Path, version):
    r = _run(tmp_path, sys.executable, BBP_NO_PIP="1",
             PYTHONPATH=str(_old_filelock(tmp_path, version)))
    assert r.returncode == 0, r.stdout + r.stderr


def test_an_unreadable_requirement_line_stops_the_install(tmp_path: Path):
    mini = tmp_path / "mini"
    (mini / "scripts").mkdir(parents=True)
    shutil.copy(REPO / "install.sh", mini)
    shutil.copy(REPO / "requirements.txt", mini)
    shutil.copy(REPO / "scripts" / "check_requirements.py", mini / "scripts")
    text = (REPO / "pyproject.toml").read_text().replace('"filelock>=4.3.0"',
                                                         '"filelock>=4.3.0,<5"')
    (mini / "pyproject.toml").write_text(text)
    r = _run(tmp_path, sys.executable, repo=mini, BBP_NO_PIP="1")
    assert r.returncode == 1
    assert "Cannot read the requirement line 'filelock>=4.3.0,<5'" in r.stderr
    assert not (tmp_path / "home" / ".claude" / "skills").exists()


def test_it_says_which_python_it_will_change(tmp_path: Path):
    r = _run(tmp_path, sys.executable, BBP_NO_PIP="1")
    assert f"Python used for the dependencies: {sys.executable}" in r.stdout


def test_install_sh_uses_no_bash_4_features():
    """macOS ships bash 3.2. No bash is available there to run this, so check the constructs."""
    code = [ln for ln in (REPO / "install.sh").read_text().splitlines()
            if not ln.lstrip().startswith("#")]
    text = "\n".join(code)
    banned = {
        r"\bmapfile\b": "mapfile", r"\breadarray\b": "readarray",
        r"declare\s+-[a-zA-Z]*[AnlurS]": "declare -A/-n/-l/-u/-r",
        r"\$\{[A-Za-z_]+(,,|\^\^|,|\^)\}": "case-changing expansion",
        r"\|&": "|&", r"&>>": "&>>", r"\bcoproc\b": "coproc",
        r"\[\[\s+-v\s": "[[ -v ]]", r"\blocal\s+-n\b": "local -n",
        r";&|;;&": "case fallthrough", r"\$\{[A-Za-z_]+@[UuLlQEPAa]\}": "${var@op}",
        r"\bwait\s+-n\b": "wait -n", r"\bprintf\s+-v\b": "printf -v",
        r"EPOCHSECONDS|EPOCHREALTIME|BASHPID": "bash 5 variable",
    }
    for pattern, label in banned.items():
        assert not re.search(pattern, text), f"install.sh uses {label}, which bash 3.2 lacks"
