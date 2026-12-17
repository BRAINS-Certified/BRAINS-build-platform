"""install.sh must check dependency versions against pyproject.toml, not only imports.

Everything runs with HOME, CLAUDE_HOME and the launcher folder pointed into a
temporary folder, and pip is switched off (BBP_NO_PIP=1), so the real machine
and its tools are never touched.
"""
import os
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
