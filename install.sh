#!/usr/bin/env bash
# InstaTrace installer for Kali Linux, Debian/Ubuntu and Arch-like systems.
#
#   ./install.sh              # install into ./.venv and link `instatrace`
#   ./install.sh --user       # link into ~/.local/bin (no sudo)
#   ./install.sh --no-link    # install only
#   ./install.sh --venv=DIR   # use a custom virtual environment
#
# The installer never asks for Instagram credentials, never elevates privileges
# silently, and never writes outside the project and the chosen launcher path.
set -euo pipefail

SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
cd "$SCRIPT_DIR"

VENV_DIR="${INSTATRACE_VENV:-$SCRIPT_DIR/.venv}"
PYTHON_BIN="${PYTHON:-python3}"
LINK_MODE="auto"

for arg in "$@"; do
  case "$arg" in
    --user) LINK_MODE="user" ;;
    --no-link) LINK_MODE="none" ;;
    --venv=*) VENV_DIR="${arg#--venv=}" ;;
    -h|--help)
      sed -n '2,10p' "$0" | sed 's/^# \{0,1\}//'
      exit 0
      ;;
    *)
      echo "Unknown option: $arg" >&2
      exit 2
      ;;
  esac
done

VERSION="$(cat VERSION)"
echo "==> InstaTrace v$VERSION installer"
echo "    project: $SCRIPT_DIR"

if ! command -v "$PYTHON_BIN" >/dev/null 2>&1; then
  echo "!! Python 3 is required. Install python3 and python3-venv first." >&2
  exit 1
fi
if ! "$PYTHON_BIN" -c 'import sys; raise SystemExit(0 if sys.version_info >= (3, 10) else 1)'; then
  echo "!! Python 3.10 or newer is required. Found: $("$PYTHON_BIN" --version)" >&2
  exit 1
fi

if [ ! -d "$VENV_DIR" ]; then
  echo "==> Creating virtual environment at $VENV_DIR"
  if ! "$PYTHON_BIN" -m venv "$VENV_DIR"; then
    echo "!! Could not create a virtual environment." >&2
    echo "   Debian/Kali: sudo apt install python3-venv" >&2
    exit 1
  fi
fi

# shellcheck source=/dev/null
. "$VENV_DIR/bin/activate"

echo "==> Installing runtime dependencies"
python -m pip install --upgrade pip wheel >/dev/null 2>&1 || true
python -m pip install -r requirements.txt
python -m pip install -e . --no-deps

mkdir -p results config
if [ ! -f config/config.json ]; then
  python -c "from instatrace.config import init_config; init_config(); print('    created config/config.json')"
fi

if [ "$LINK_MODE" = "none" ]; then
  echo "==> Skipping command launcher (--no-link)"
elif [ "$LINK_MODE" = "user" ]; then
  mkdir -p "$HOME/.local/bin"
  ln -sf "$VENV_DIR/bin/instatrace" "$HOME/.local/bin/instatrace"
  echo "==> Linked launcher: $HOME/.local/bin/instatrace"
  case ":$PATH:" in
    *":$HOME/.local/bin:"*) ;;
    *) echo "    Add to your shell profile: export PATH=\"\$HOME/.local/bin:\$PATH\"" ;;
  esac
else
  if [ -w /usr/local/bin ] || [ "$(id -u)" -eq 0 ]; then
    ln -sf "$VENV_DIR/bin/instatrace" /usr/local/bin/instatrace
    echo "==> Linked launcher: /usr/local/bin/instatrace"
  else
    mkdir -p "$HOME/.local/bin"
    ln -sf "$VENV_DIR/bin/instatrace" "$HOME/.local/bin/instatrace"
    echo "==> No write access to /usr/local/bin; linked: $HOME/.local/bin/instatrace"
    echo "    Add ~/.local/bin to PATH if 'instatrace' is not found."
  fi
fi

cat <<EOF

==> Installation complete.

    instatrace                         # interactive menu
    instatrace --username NAME         # prompt-free session for one account
    instatrace --username NAME --module all --no-update-check
    instatrace --help                  # all options

    Saved links: results/<username>/*.txt
    Sources:     config/config.json (created once, never overwritten)
    Updates:     menu [11] check, [12] install signed release

    Public or explicitly authorized data only. Stay ethical.
EOF
