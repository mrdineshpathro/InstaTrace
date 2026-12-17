#!/data/data/com.termux/files/usr/bin/bash
# InstaTrace installer for Termux (Android).
#
#   pkg install git
#   git clone https://github.com/mrdineshpathro/InstaTrace.git
#   cd InstaTrace && bash install-termux.sh
set -euo pipefail

SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
cd "$SCRIPT_DIR"

VENV_DIR="${INSTATRACE_VENV:-$SCRIPT_DIR/.venv}"

if ! command -v pkg >/dev/null 2>&1; then
  echo "!! This script is meant for Termux. Use ./install.sh on desktop Linux." >&2
  exit 1
fi

VERSION="$(cat VERSION)"
echo "==> InstaTrace v$VERSION · Termux installer"

echo "==> Installing Termux packages"
pkg update -y
pkg install -y python git tzdata openssl libffi

# cryptography is available as a Termux package on most devices. Reusing it
# avoids a local Rust build; pip falls back to the wheel if this is unavailable.
pkg install -y python-cryptography >/dev/null 2>&1 || true

if [ ! -d "$VENV_DIR" ]; then
  echo "==> Creating virtual environment at $VENV_DIR"
  python -m venv --system-site-packages "$VENV_DIR"
fi

# shellcheck source=/dev/null
. "$VENV_DIR/bin/activate"

echo "==> Installing Python dependencies"
python -m pip install --upgrade pip wheel >/dev/null 2>&1 || true
python -m pip install -r requirements.txt
python -m pip install -e . --no-deps

mkdir -p results config
if [ ! -f config/config.json ]; then
  python -c "from instatrace.config import init_config; init_config(); print('    created config/config.json')"
fi

mkdir -p "$PREFIX/bin"
ln -sf "$VENV_DIR/bin/instatrace" "$PREFIX/bin/instatrace"

cat <<EOF

==> Installation complete.

    instatrace
    instatrace --username NAME --module all --no-update-check
    instatrace --help

    Saved links: results/<username>/*.txt
    Tip: termux-setup-storage && cp -r results ~/storage/downloads/

    Public or explicitly authorized data only. Stay ethical.
EOF
