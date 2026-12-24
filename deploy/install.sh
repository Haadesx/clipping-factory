#!/bin/sh
# Installs, upgrades or rolls back the clip factory. See DEPLOYMENT.md, or: ./deploy/install.sh --help
set -eu
here=$(CDPATH='' cd -- "$(dirname -- "$0")" && pwd)
case "$(uname -s)" in Darwin) PATH="$PATH:/opt/homebrew/bin:/usr/local/bin"; export PATH ;; esac
for py in python3 python3.14 python3.13 python3.12 python3.11 python3.10; do
  if command -v "$py" >/dev/null 2>&1 && "$py" -c 'import sys; sys.exit(sys.version_info < (3, 10))'; then
    exec "$py" -I "$here/install.py" "$@"
  fi
done
if command -v uv >/dev/null 2>&1; then                   # macOS brings Python 3.9 or none, and uv is needed anyway
  exec uv run --no-project --quiet --python 3.12 -- python -I "$here/install.py" "$@"
fi
echo "Python 3.10 or newer, or uv, is needed to run the installer. On a Mac: brew install uv. On Debian or Ubuntu: sudo apt install python3" >&2
exit 1
