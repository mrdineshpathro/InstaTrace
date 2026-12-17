#!/usr/bin/env bash
# InstaTrace OSINT installer for Kali Linux / Debian / Ubuntu / Arch-like systems.
#
#   ./install.sh              # install into ./.venv and link `instatrace`
#   ./install.sh --user       # link launcher into ~/.local/bin (no sudo)
#   ./install.sh --no-link    # install only, do not create a command launcher
#
# The installer never installs a browser automation stack, never asks for
# Instagram credentials, and never modifies system Python packages.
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
      sed -n '2,12p' "$0" | sed 's/^# \{0,1\}//'
      exit 0
      ;;
    *)
      echo "Unknown option: $arg" >&2
      exit 2
      ;;
  esac
done

echo "==> InstaTrace OSINT v2.0.0 installer"
echo "    project: $SCRIPT_DIR"

if ! command -v "$PYTHON_BIN" >/dev/null 2>&1; then
  echo "!! Python 3 is required. Install it first (e.g. sudo apt install python3 python3-venv)." >&2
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
    echo "   Arch:        sudo pacman -S python" >&2
    exit 1
  fi
fi

# shellcheck source=/dev/null
. "$VENV_DIR/bin/activate"

echo "==> Installing Python dependencies"
python -m pip install --upgrade pip wheel >/dev/null
python -m pip install -r requirements.txt

echo "==> Installing InstaTrace (editable)"
python -m pip install -e .

mkdir -p results database config
if [ ! -f config/config.toml ]; then
  python -c "from instatrace.config import init_config; init_config(); print('    created config/config.toml')"
fi

if [ "$LINK_MODE" = "none" ]; then
  echo "==> Skipping command launcher (--no-link)"
elif [ "$LINK_MODE" = "user" ]; then
  mkdir -p "$HOME/.local/bin"
  ln -sf "$VENV_DIR/bin/instatrace" "$HOME/.local/bin/instatrace"
  echo "==> Linked launcher: $HOME/.local/bin/instatrace"
  case ":$PATH:" in
    *":$HOME/.local/bin:"*) ;;
    *) echo "    Add this to your shell profile: export PATH=\"\$HOME/.local/bin:\$PATH\"" ;;
  esac
else
  if [ -w /usr/local/bin ] || [ "$(id -u)" -eq 0 ]; then
    ln -sf "$VENV_DIR/bin/instatrace" /usr/local/bin/instatrace
    echo "==> Linked launcher: /usr/local/bin/instatrace"
  else
    mkdir -p "$HOME/.local/bin"
    ln -sf "$VENV_DIR/bin/instatrace" "$HOME/.local/bin/instatrace"
    echo "==> No write access to /usr/local/bin; linked launcher: $HOME/.local/bin/instatrace"
    echo "    Add ~/.local/bin to PATH if 'instatrace' is not found."
  fi
fi

cat <<'EOF'

==> Installation complete.

    instatrace                 # interactive menu
    instatrace --help          # all commands
    instatrace scan -u example # run a scan
    instatrace web             # dashboard at http://127.0.0.1:8080
    source .venv/bin/activate  # or activate the environment manually

    Only public or explicitly authorized data. Stay ethical.
EOF
