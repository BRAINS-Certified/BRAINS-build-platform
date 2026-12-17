#!/usr/bin/env bash
# Install the BRAINS Build Platform for the current user (Linux, macOS, WSL).
#
#   ./install.sh            install or update
#   ./install.sh --check    show what is installed, change nothing
#
# Copies the skills to ~/.claude/skills/, the agents to ~/.claude/agents/build/,
# and writes a `bbp` launcher to ~/.local/bin/. Whatever was there before is
# moved to ~/.claude/backups/build-platform-<timestamp>/ first, so an update
# can be undone by copying that folder back.
set -euo pipefail

here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
claude_home="${CLAUDE_HOME:-$HOME/.claude}"
skills_dir="$claude_home/skills"
agents_dir="$claude_home/agents/build"
bin_dir="${BBP_BIN_DIR:-$HOME/.local/bin}"
python="${PYTHON:-python3}"

if [[ "${1:-}" == "--check" ]]; then
  echo "skills installed: $(ls -d "$skills_dir"/build-* 2>/dev/null | wc -l) (repo has $(ls -d "$here"/skills/build-* | wc -l))"
  echo "agents installed: $(ls "$agents_dir"/build-*.md 2>/dev/null | wc -l) (repo has $(ls "$here"/agents/build-*.md | wc -l))"
  if [[ -x "$bin_dir/bbp" ]]; then "$bin_dir/bbp" --version; else echo "bbp launcher: not installed"; fi
  exit 0
fi

# 1. The Python dependencies must be importable and at least the minimum version in
#    pyproject.toml. Importing is not enough: an update can leave an old copy of a
#    library in place, and an old copy can carry fixed security problems (filelock
#    below 4.3.0 is one). THIS SCRIPT RUNS PIP: anything missing or too old is
#    installed or upgraded in the Python chosen with PYTHON (default python3), at
#    the versions reviewed in requirements.txt (pip -c). Set BBP_NO_PIP=1 to be
#    told what to do instead, with nothing installed.
#    Written for bash 3.2 (macOS): no bash 4 features.
checker="$here/scripts/check_requirements.py"
requirement_check() {
  "$python" "$checker" "$here/pyproject.toml"
}

echo "Python used for the dependencies: $("$python" "$checker" --python 2>/dev/null || echo "$python (could not be started)")"
rc=0
stale="$(requirement_check)" || rc=$?
if [[ "$rc" -eq 3 ]]; then
  echo "Stopped: a dependency line in $here/pyproject.toml could not be read (see above)." >&2
  exit 1
elif [[ "$rc" -eq 4 ]]; then
  echo "Stopped: $here/pyproject.toml itself could not be read (see above)." >&2
  exit 1
elif [[ "$rc" -ne 0 ]]; then
  echo "Could not check the dependency minimums in $here/pyproject.toml with $python." >&2
  echo "Python 3.11 or newer is needed (re-run with PYTHON=/path/to/python)." >&2
  exit 1
fi
if [[ -n "$stale" ]]; then
  echo "Dependencies missing or older than pyproject.toml allows:"
  echo "$stale" | sed 's/^/  /'
  if [[ "${BBP_NO_PIP:-}" != "1" ]]; then
    if [[ ! -f "$here/requirements.txt" ]]; then
      echo "requirements.txt is missing, so the reviewed versions cannot be used. Stopping." >&2
      exit 1
    fi
    reqs=()
    while IFS= read -r line; do
      if [[ -n "$line" ]]; then reqs+=("$line"); fi
    done <<EOF
$stale
EOF
    printf 'Running pip: %s -m pip install --upgrade -c %s' "$python" "$here/requirements.txt"
    for req in "${reqs[@]}"; do printf " '%s'" "$req"; done
    printf '\n'
    if "$python" -m pip install --upgrade -c "$here/requirements.txt" "${reqs[@]}"; then
      rc=0
      after="$(requirement_check)" || rc=$?
      if [[ "$rc" -ne 0 || -n "$after" ]]; then
        echo "pip ran but the versions above are still not met (is PYTHON a different interpreter from pip's?)." >&2
        exit 1
      fi
    else
      echo "pip could not install them." >&2
      echo "Install them yourself, or create a virtual environment and re-run with PYTHON=/path/to/venv/bin/python." >&2
      exit 1
    fi
  else
    echo "BBP_NO_PIP=1: nothing was installed. Install them, for example:" >&2
    echo "  $python -m pip install --upgrade -c $here/requirements.txt $(echo "$stale" | sed "s/.*/'&'/" | tr '\n' ' ')" >&2
    echo "or create a virtual environment and re-run with PYTHON=/path/to/venv/bin/python." >&2
    exit 1
  fi
fi
if ! "$python" -c "import pydantic, ruamel.yaml, jinja2, httpx, click, rich, filelock" 2>/dev/null; then
  echo "Missing Python dependencies. Install them, for example:" >&2
  echo "  $python -m pip install --user -c $here/requirements.txt pydantic ruamel.yaml jinja2 httpx click rich 'filelock>=4.3.0'" >&2
  echo "or create a virtual environment and re-run with PYTHON=/path/to/venv/bin/python." >&2
  exit 1
fi

# 2. Back up what is there.
stamp="$(date +%Y%m%d-%H%M%S)"
backup="$claude_home/backups/build-platform-$stamp"
mkdir -p "$skills_dir" "$agents_dir" "$bin_dir"
if compgen -G "$skills_dir/build-*" >/dev/null || compgen -G "$agents_dir/build-*.md" >/dev/null; then
  mkdir -p "$backup/skills" "$backup/agents"
  for d in "$skills_dir"/build-*; do [[ -e "$d" ]] && mv "$d" "$backup/skills/"; done
  for f in "$agents_dir"/build-*.md; do [[ -e "$f" ]] && mv "$f" "$backup/agents/"; done
  echo "Previous install moved to $backup"
fi

# 3. Skills and agents.
for d in "$here"/skills/build-*; do cp -r "$d" "$skills_dir/"; done
cp "$here"/agents/build-*.md "$agents_dir/"
echo "Installed $(ls -d "$here"/skills/build-* | wc -l) skills and $(ls "$here"/agents/build-*.md | wc -l) agents."

# 4. The launcher.
cat > "$bin_dir/bbp" <<LAUNCH
#!/usr/bin/env bash
# BRAINS Build Platform launcher (written by install.sh).
export PYTHONPATH="$here/src\${PYTHONPATH:+:\$PYTHONPATH}"
export PYTHONSAFEPATH=1
exec "$python" -m build_platform.cli.main "\$@"
LAUNCH
chmod +x "$bin_dir/bbp"
echo "Launcher: $bin_dir/bbp ($("$bin_dir/bbp" --version))"
# Agents call `bbp` from non-login shells, where ~/.local/bin is often not on
# the PATH. If so, link it into /usr/local/bin (directly, or with sudo if that
# works without a password); otherwise say what to do.
if ! command -v bbp >/dev/null 2>&1; then
  if ln -sf "$bin_dir/bbp" /usr/local/bin/bbp 2>/dev/null \
     || sudo -n ln -sf "$bin_dir/bbp" /usr/local/bin/bbp 2>/dev/null; then
    echo "Linked /usr/local/bin/bbp"
  else
    echo "Note: $bin_dir is not on your PATH. Add it, or run:"
    echo "  sudo ln -sf $bin_dir/bbp /usr/local/bin/bbp"
  fi
fi

echo
echo "Next: open Claude Code in a project folder and run /build-init."
echo "Open Claude Code sessions usually pick up the new skills and agents by themselves;"
echo "restart a session only if /build-phase or the new agents are not listed."
