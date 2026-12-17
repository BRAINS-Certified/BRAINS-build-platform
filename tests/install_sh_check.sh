#!/bin/bash
# Check install.sh under Apple's bash 3.2 (macOS). Run by the "installer (macos)" CI job.
# Everything happens in a temporary folder; nothing outside it is touched.
# Usage: tests/install_sh_check.sh <python3.11+ used to create the venvs>
set -u
BASEPY="${1:-python3}"
REPO="$(cd "$(dirname "$0")/.." && pwd)"
TMP="$(mktemp -d)"
trap 'rm -rf "$TMP"' EXIT
fails=0

echo "bash used for install.sh: $(/bin/bash --version | head -1)"
case "$(/bin/bash -c 'echo "${BASH_VERSINFO[0]}"')" in
  3) ;;
  *) echo "FAIL /bin/bash is not bash 3.x, so this test would prove nothing"; exit 1 ;;
esac

check() { if [ "$2" = "0" ]; then echo "PASS $1"; else echo "FAIL $1"; fails=$((fails+1)); fi; }

newenv() { # name -> prints python path, with old filelock
  "$BASEPY" -m venv "$TMP/venv-$1" || exit 1
  "$TMP/venv-$1/bin/pip" install --quiet -c "$REPO/requirements.txt" pydantic ruamel.yaml jinja2 httpx click rich || exit 1
  "$TMP/venv-$1/bin/pip" install --quiet "filelock==3.20.0" || exit 1
  echo "$TMP/venv-$1/bin/python"
}
flv() { "$1" -c "import importlib.metadata as m; print(m.version('filelock'))"; }
install() { # name python [extra env...]
  local name="$1" py="$2"; shift 2
  mkdir -p "$TMP/home-$name/bin"
  env "$@" HOME="$TMP/home-$name" CLAUDE_HOME="$TMP/home-$name/.claude" \
      BBP_BIN_DIR="$TMP/home-$name/bin" PYTHON="$py" PATH="$TMP/home-$name/bin:/usr/bin:/bin" \
      /bin/bash "$REPO/install.sh" > "$TMP/out-$name" 2>&1
  echo $? > "$TMP/rc-$name"
}

# 1. Nothing installed in the venv at all (bare venv, no dependencies).
"$BASEPY" -m venv "$TMP/venv-bare" || exit 1
install bare "$TMP/venv-bare/bin/python"
rc=$(cat "$TMP/rc-bare"); cat "$TMP/out-bare"
check "nothing installed: exits 0" "$rc"
check "nothing installed: dependencies installed" "$("$TMP/venv-bare/bin/python" -c 'import filelock, pydantic' 2>/dev/null; echo $?)"
check "nothing installed: launcher written" "$([ -x "$TMP/home-bare/bin/bbp" ]; echo $?)"

# 2. Old filelock replaced by the pinned version.
py="$(newenv old)"
install old "$py"; cat "$TMP/out-old"
check "old filelock: exits 0" "$(cat "$TMP/rc-old")"
check "old filelock: now the pinned version" "$([ "$(flv "$py")" = "$(sed -n 's/^filelock==\(.*\)$/\1/p' "$REPO/requirements.txt")" ]; echo $?)"

# 3. BBP_NO_PIP=1 with an old version: stop, change nothing.
py="$(newenv nopip)"
install nopip "$py" BBP_NO_PIP=1; cat "$TMP/out-nopip"
check "BBP_NO_PIP: exits 1" "$([ "$(cat "$TMP/rc-nopip")" = 1 ]; echo $?)"
check "BBP_NO_PIP: filelock unchanged" "$([ "$(flv "$py")" = 3.20.0 ]; echo $?)"
check "BBP_NO_PIP: no launcher" "$([ ! -e "$TMP/home-nopip/bin/bbp" ]; echo $?)"
check "BBP_NO_PIP: no skills" "$([ ! -e "$TMP/home-nopip/.claude/skills" ]; echo $?)"

# 4. Up to date (the venv from case 2), pip switched off: nothing to do.
install uptodate "$TMP/venv-old/bin/python" BBP_NO_PIP=1; cat "$TMP/out-uptodate"
check "up to date: exits 0" "$(cat "$TMP/rc-uptodate")"

# 5. The installed launcher runs.
"$TMP/home-old/bin/bbp" --help > "$TMP/help" 2>&1
check "bbp --help from the installed launcher" "$?"
head -3 "$TMP/help"

[ "$fails" = 0 ] && echo "All install.sh checks passed." || { echo "FAILED: $fails check(s)"; exit 1; }
