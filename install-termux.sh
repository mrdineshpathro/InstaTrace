#!/data/data/com.termux/files/usr/bin/bash
# InstaTrace OSINT installer for Termux (Android).
#
#   pkg install git
#   git clone https://github.com/mrdineshpathro/InstaTrace.git
#   cd InstaTrace && bash install-termux.sh
#
# Optional but recommended: `termux-setup-storage` so reports can be opened
# from shared storage, and `pkg install x11-repo` + a browser if you want
# `--open` to launch the HTML report.
set -euo pipefail

SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
cd "$SCRIPT_DIR"

VENV_DIR="${INSTATRACE_VENV:-$SCRIPT_DIR/.venv}"

echo "==> InstaTrace OSINT v2.0.0 · Termux installer"

if ! command -v pkg >/dev/null 2>&1; then
  echo "!! This script is meant for Termux. Use ./install.sh on desktop Linux." >&2
  exit 1
fi

echo "==> Installing Termux packages (python, git, tzdata)"
pkg update -y
pkg install -y python git tzdata

python -c 'import sys; raise SystemExit(0 if sys.version_info >= (3, 10) else 1)' || {
  echo "!! Python 3.10+ is required. Run 'pkg upgrade' and try again." >&2
  exit 1
}

if [ ! -d "$VENV_DIR" ]; then
  echo "==> Creating virtual environment at $VENV_DIR"
  python -m venv "$VENV_DIR"
fi

# shellcheck source=/dev/null
. "$VENV_DIR/bin/activate"

echo "==> Installing Python dependencies"
python -m pip install --upgrade pip wheel >/dev/null
python -m pip install -r requirements.txt
python -m pip install -e .

mkdir -p results database config
if [ ! -f config/config.toml ]; then
  python -c "from instatrace.config import init_config; init_config(); print('    created config/config.toml')"
fi

mkdir -p "$PREFIX/bin"
ln -sf "$VENV_DIR/bin/instatrace" "$PREFIX/bin/instatrace"

cat <<'EOF'

==> Installation complete.

    instatrace                  # interactive menu
    instatrace --help
    instatrace scan -u example
    instatrace web             # open http://127.0.0.1:8080 in your mobile browser

    Reports live in ./results/<username>/report.html
    Tip: run `termux-setup-storage` and copy the report to ~/storage/downloads
    to open it in a mobile browser.

    Only public or explicitly authorized data. Stay ethical.
EOF
